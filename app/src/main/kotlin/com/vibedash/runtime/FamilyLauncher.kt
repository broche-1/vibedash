package com.vibedash.runtime

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.graphics.Color
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.drawable.GradientDrawable
import android.view.View
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.view.Gravity
import android.view.WindowManager
import android.widget.*
import org.json.JSONObject
import java.security.KeyStore
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.ExecutorService
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec

internal object ParentPin {
    fun matches(pin: CharArray, verifier: JSONObject): Boolean {
        val spec = PBEKeySpec(pin, Base64.getUrlDecoder().decode(verifier.getString("salt")), 600_000, 256)
        return try {
            require(verifier.getInt("iterations") == 600_000)
            MessageDigest.isEqual(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded,
                Base64.getUrlDecoder().decode(verifier.getString("digest")))
        } finally { spec.clearPassword(); pin.fill('\u0000') }
    }
}

/** Private native state: neither the manifest nor the verifier enters a WebView. */
internal class FamilyLauncher(private val activity: Activity, private val key: String, private val executor: ExecutorService) {
    private val prefs = activity.getSharedPreferences("family_launcher", Context.MODE_PRIVATE)
    private val alias = "family-launcher-$key"
    var manifest: JSONObject? = load()
        private set
    var dialog: AlertDialog? = null
        private set
    val enabled get() = manifest?.optBoolean("enabled") == true
    val items: List<JSONObject> get() = manifest?.optJSONArray("items")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } }.orEmpty()
    fun accept(value: JSONObject) {
        // Parse and validate everything before replacing the last working manifest.
        require(value.getJSONArray("items").length() <= 32)
        val a = value.getJSONArray("items")
        for (i in 0 until a.length()) {
            val item = a.getJSONObject(i)
            require(item.getString("id").matches(Regex("[a-f0-9]{32}")))
            require(item.getString("deployment_id").matches(Regex("[a-f0-9]{32}")))
            require(DeviceRegistry.parseAppUrl(item.getString("url")) != null)
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, secret())
        val bytes = cipher.doFinal(value.toString().toByteArray(Charsets.UTF_8))
        check(prefs.edit().putBoolean("$key:enabled", value.getBoolean("enabled"))
            .putString(key, Base64.getEncoder().encodeToString(cipher.iv + bytes)).commit())
        manifest = value
        previews.keys.retainAll(items.filter { !it.getBoolean("hidden") && !it.getBoolean("requires_pin") }
            .map { it.getString("deployment_id") }.toSet())
    }
    // A missing/corrupt encrypted cache must never fall back to opening the old protected page.
    val requiresHome get() = enabled || prefs.getBoolean("$key:enabled", false)
    private fun secret(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    private fun load(): JSONObject? = runCatching {
        val bytes = Base64.getDecoder().decode(prefs.getString(key, null) ?: return null)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, secret(), GCMParameterSpec(128, bytes.copyOfRange(0,12)))
        JSONObject(String(cipher.doFinal(bytes.copyOfRange(12,bytes.size)), Charsets.UTF_8))
    }.getOrNull()
    fun clear() {
        dismiss()
        previews.clear()
        prefs.edit().remove("$key:received").remove(key).remove("$key:enabled").remove("$key:failures").remove("$key:until").commit()
        KeyStore.getInstance("AndroidKeyStore").apply { load(null); deleteEntry(alias) }
        manifest = null
    }
    fun dismiss() { dialog?.dismiss(); dialog = null }
    fun consume(command: JSONObject?, elapsed: Long): String? {
        if (command == null || elapsed >= command.optLong("seconds_left") * 1000L) return null
        val id = command.getString("id")
        if (prefs.getString("$key:received", null) == id) return null
        if (!prefs.edit().putString("$key:received", id).commit()) return null
        return command.getString("target")
    }

    fun select(item: JSONObject, open: (JSONObject) -> Unit) {
        if (item.getBoolean("requires_pin")) unlock(item, open) else open(item)
    }

    // At most 32 small, process-local previews. Never photograph the window or PIN overlay.
    private val previews = mutableMapOf<String, Bitmap>()
    fun capture(tile: String, release: String?, view: View) {
        if (release == null || view.width <= 0 || view.height <= 0 ||
            items.none { it.getString("id") == tile && it.getString("deployment_id") == release &&
                !it.getBoolean("hidden") && !it.getBoolean("requires_pin") }) return
        runCatching {
            val bitmap = Bitmap.createBitmap(288, 162, Bitmap.Config.RGB_565)
            val canvas = Canvas(bitmap)
            val scale = maxOf(288f / view.width, 162f / view.height)
            canvas.translate((288 - view.width * scale)/2, (162 - view.height * scale)/2)
            canvas.scale(scale, scale)
            val video = (view as? ArtworkView)?.getChildAt(0) as? android.view.TextureView
            if (video != null) {
                if (video.getBitmap(bitmap) == null) return
            } else view.draw(canvas)
            previews[release] = bitmap
        }
    }

    private fun panel(start: Int, end: Int) =
        GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(start, end)).apply {
            cornerRadius = dp(16).toFloat()
        }

    fun home(open: (JSONObject) -> Unit): View = ScrollView(activity).apply {
        setBackgroundColor(Color.rgb(245,246,237))
        alpha = 0f
        animate().alpha(1f).setDuration(160).start()
        addView(LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24),dp(24),dp(24),dp(32))
            val device = DeviceRegistry.fromConfiguration(activity)
            addView(LinearLayout(activity).apply {
                gravity = Gravity.CENTER_VERTICAL
                addView(TextView(activity).apply {
                    text = "Wonderframed"; textSize = 26f
                    setTextColor(Color.rgb(25,47,41)); isAccessibilityHeading = true
                }, LinearLayout.LayoutParams(0,-2,1f))
                if (device != null) addView(Button(activity).apply {
                    text = "Portal QR"; isAllCaps = false
                    setOnClickListener { showPortalCode(device.portalLink()) }
                })
            })
            val visible = items.filter { !it.getBoolean("hidden") }
            if (visible.isEmpty()) addView(TextView(activity).apply { text = "Your tablet is paired. Scan Portal QR with your phone, then connect your assistant to create your first screen."; textSize = 20f; setTextColor(Color.DKGRAY) })
            val width = resources.configuration.screenWidthDp
            val columns = minOf(visible.size.coerceAtLeast(1), (width / 230).coerceIn(1,4))
            val height = dp(((width - 48) / columns - 20).coerceIn(120, 520) * 9 / 16)
            visible.chunked(columns).forEach { group ->
                val row = LinearLayout(activity).apply { weightSum = columns.toFloat() }
                addView(row, LinearLayout.LayoutParams(-1,-2).apply { topMargin = dp(20) })
                group.forEach { item ->
                    val url = DeviceRegistry.parseAppUrl(item.getString("url"))!!
                    val app = device?.appReleaseId(url)
                    val media = device?.mediaFileName(url)
                    val cached = (app != null && activity.filesDir.resolve("apps/$key/$app.json").isFile) ||
                        (media != null && activity.cacheDir.resolve("media/$key/$media").isFile)
                    val locked = item.getBoolean("requires_pin")
                    val title = item.getString("title")
                    val colors = when (item.getString("kind")) {
                        "game" -> 0xff6342a0.toInt() to 0xffbc6490.toInt()
                        "art" -> 0xff994a36.toInt() to 0xffdf9456.toInt()
                        else -> 0xff153e43.toInt() to 0xff468971.toInt()
                    }
                    row.addView(LinearLayout(activity).apply {
                        orientation = LinearLayout.VERTICAL
                        isFocusable = true
                        val ripple = android.util.TypedValue()
                        context.theme.resolveAttribute(android.R.attr.selectableItemBackground, ripple, true)
                        foreground = context.getDrawable(ripple.resourceId)
                        addView(FrameLayout(activity).apply {
                            background = panel(colors.first, colors.second)
                            clipToOutline = true
                            val preview = if (locked) null else previews[item.getString("deployment_id")]
                            if (preview != null) addView(ImageView(activity).apply {
                                setImageBitmap(preview); scaleType = ImageView.ScaleType.CENTER_CROP
                            }, FrameLayout.LayoutParams(-1,-1))
                            else addView(TextView(activity).apply {
                                text = if (locked) "🔒" else title.substring(0, title.offsetByCodePoints(0, 1)).uppercase()
                                gravity = Gravity.CENTER; textSize = 40f; setTextColor(Color.WHITE)
                            }, FrameLayout.LayoutParams(-1,-1))
                        }, LinearLayout.LayoutParams(-1,height))
                        addView(TextView(activity).apply {
                            text = title; textSize = 19f; maxLines = 2
                            ellipsize = android.text.TextUtils.TruncateAt.END
                            setTextColor(Color.rgb(25,47,41)); setPadding(0,dp(8),0,0)
                        })
                        addView(TextView(activity).apply {
                            text = (if (locked) "Tablet PIN · " else "") + if (cached) "Saved offline" else "Needs internet"
                            textSize = 13f; setTextColor(Color.DKGRAY)
                        })
                        setOnClickListener { select(item,open) }
                    }, LinearLayout.LayoutParams(0,-2,1f).apply { marginStart = dp(10); marginEnd = dp(10) })
                }
            }
        })
    }
    private fun dp(value: Int): Int = (value * activity.resources.displayMetrics.density).toInt()

    private fun portalCode(url: String, size: Int): Bitmap {
        // Public portal URL only. No device credential, pairing code, or PIN in the QR.
        val code = QRCodeWriter().encode(url, BarcodeFormat.QR_CODE, size, size)
        val pixels = IntArray(code.width * code.height) { index ->
            if (code[index % code.width, index / code.width]) Color.BLACK else Color.WHITE
        }
        return Bitmap.createBitmap(pixels, code.width, code.height, Bitmap.Config.ARGB_8888)
    }

    private fun showPortalCode(url: String) {
        dismiss()
        val size = dp(256)
        val content = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setPadding(dp(20),dp(16),dp(20),dp(16))
            addView(ImageView(activity).apply {
                setImageBitmap(portalCode(url,size))
                contentDescription = "Portal QR code"
            }, LinearLayout.LayoutParams(size,size))
            addView(TextView(activity).apply {
                text = "Scan with your phone’s camera to open your Wonderframed portal."
                textSize = 16f; gravity = Gravity.CENTER
            })
        }
        dialog = AlertDialog.Builder(activity).setTitle("Open portal on your phone")
            .setView(content).setNegativeButton(android.R.string.cancel,null).show()
    }

    private fun unlock(item: JSONObject, open: (JSONObject) -> Unit) {
        dismiss()
        val revision = manifest?.getInt("revision") ?: return
        val verifier = manifest?.optJSONObject("pin_verifier") ?: return
        var entered = ""
        var busy = false
        var session: AlertDialog? = null
        val content = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; setPadding(24,16,24,16) }
        val message = TextView(activity).apply { text = "Enter tablet PIN"; textSize = 22f; gravity = Gravity.CENTER }
        content.addView(message)
        val pad = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL }
        content.addView(pad)
        fun update() {
            val remaining = prefs.getLong("$key:until",0) - System.currentTimeMillis()
            message.text = if (remaining > 0) "Try again in ${(remaining+999)/1000} seconds" else if (entered.isEmpty()) "Enter tablet PIN" else "●".repeat(entered.length)
        }
        listOf(listOf("1","2","3"),listOf("4","5","6"),listOf("7","8","9"),listOf("Clear","0","⌫")).forEach { row ->
            pad.addView(LinearLayout(activity).apply {
                row.forEach { label -> addView(Button(activity).apply {
                    text = label; textSize = 22f; minHeight = 64
                    setOnClickListener {
                        if (busy) return@setOnClickListener
                        if (prefs.getLong("$key:until",0) > System.currentTimeMillis()) { update(); return@setOnClickListener }
                        entered = when(label) { "Clear" -> ""; "⌫" -> entered.dropLast(1); else -> entered + label }
                        update()
                        if (entered.length == 6) {
                            busy = true
                            val candidate = entered.toCharArray(); entered = ""
                            executor.execute {
                                val correct = runCatching { ParentPin.matches(candidate, verifier) }.getOrDefault(false)
                                candidate.fill('\u0000')
                                activity.runOnUiThread {
                                    busy = false
                                    if (manifest?.getInt("revision") != revision) return@runOnUiThread
                                    if (correct) {
                                        prefs.edit().remove("$key:failures").remove("$key:until").commit()
                                        if (dialog === session && session?.isShowing == true) { dismiss(); open(item) }
                                    } else {
                                        val count = prefs.getInt("$key:failures",0)+1
                                        val delay = if (count >= 5) (30_000L shl ((count-5).coerceAtMost(5))).coerceAtMost(900_000L) else 0L
                                        prefs.edit().putInt("$key:failures",count.coerceAtMost(100)).putLong("$key:until",System.currentTimeMillis()+delay).commit()
                                        if (dialog !== session || session?.isShowing != true) return@runOnUiThread
                                        update()
                                        if (delay == 0L) message.text = "Incorrect PIN. Try again."
                                    }
                                }
                            }
                        }
                    }
                }, LinearLayout.LayoutParams(0,-2,1f)) }
            })
        }
        update()
        session = AlertDialog.Builder(activity).setTitle(item.getString("title")).setView(content)
            .setNegativeButton(android.R.string.cancel,null).create().also {
                it.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                it.show()
                it.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            }
        dialog = session
    }
}
