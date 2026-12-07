package com.vibedash.runtime

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.SurfaceTexture
import android.media.MediaPlayer
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.widget.FrameLayout
import android.widget.ImageView
import java.io.File

internal class ArtworkView(context: Context) : FrameLayout(context) {
    private var player: MediaPlayer? = null
    private var surface: Surface? = null
    private var prepared = false
    private var foreground = false
    private var videoWidth = 0
    private var videoHeight = 0

    init {
        setBackgroundColor(Color.BLACK)
    }

    fun showImage(bitmap: Bitmap, ready: () -> Unit) {
        addView(ImageView(context).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            setImageBitmap(bitmap)
        }, LayoutParams(MATCH_PARENT, MATCH_PARENT))
        postOnAnimation { ready() }
    }

    fun showLoop(file: File, ready: () -> Unit, failed: () -> Unit) {
        val texture = TextureView(context)
        var announced = false
        var rendering = false
        var textureUpdated = false
        fun announceFrame() {
            if (!announced && rendering && textureUpdated) {
                announced = true
                ready()
            }
        }
        texture.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(surfaceTexture: SurfaceTexture, width: Int, height: Int) {
                try {
                    val output = Surface(surfaceTexture)
                    surface = output
                    val media = MediaPlayer()
                    player = media
                    media.setSurface(output)
                    file.inputStream().use { media.setDataSource(it.fd) }
                    media.isLooping = true
                    media.setVolume(0f, 0f)
                    media.setOnPreparedListener {
                        prepared = true
                        if (foreground) it.start()
                    }
                    media.setOnVideoSizeChangedListener { _, w, h ->
                        videoWidth = w
                        videoHeight = h
                        fitVideo(texture, this@ArtworkView.width, this@ArtworkView.height)
                    }
                    media.setOnInfoListener { _, event, _ ->
                        if (event == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START) {
                            rendering = true
                            announceFrame()
                            true
                        } else {
                            false
                        }
                    }
                    media.setOnErrorListener { _, _, _ ->
                        failed()
                        true
                    }
                    media.prepareAsync()
                } catch (_: Exception) {
                    failed()
                }
            }

            override fun onSurfaceTextureSizeChanged(surfaceTexture: SurfaceTexture, width: Int, height: Int) = Unit

            override fun onSurfaceTextureDestroyed(surfaceTexture: SurfaceTexture): Boolean {
                release()
                return true
            }

            override fun onSurfaceTextureUpdated(surfaceTexture: SurfaceTexture) {
                textureUpdated = true
                announceFrame()
            }
        }
        addOnLayoutChangeListener { _, left, top, right, bottom, _, _, _, _ ->
            fitVideo(texture, right - left, bottom - top)
        }
        addView(texture, LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))
    }

    private fun fitVideo(texture: TextureView, width: Int, height: Int) {
        if (videoWidth <= 0 || videoHeight <= 0 || width <= 0 || height <= 0) return
        val scale = minOf(width.toDouble() / videoWidth, height.toDouble() / videoHeight)
        val layout = texture.layoutParams
        val targetWidth = (videoWidth * scale).toInt().coerceAtLeast(1)
        val targetHeight = (videoHeight * scale).toInt().coerceAtLeast(1)
        if (layout.width != targetWidth || layout.height != targetHeight) {
            layout.width = targetWidth
            layout.height = targetHeight
            texture.layoutParams = layout
        }
    }

    fun setForeground(active: Boolean) {
        foreground = active
        if (!prepared) return
        player?.let {
            if (active) it.start()
            else if (it.isPlaying) it.pause()
        }
    }

    fun release() {
        prepared = false
        player?.release()
        player = null
        surface?.release()
        surface = null
    }
}
