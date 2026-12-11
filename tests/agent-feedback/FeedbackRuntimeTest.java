package com.vibedash.runtime;

import android.app.Activity;
import android.content.Intent;
import android.test.InstrumentationTestCase;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.TextView;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

/** Isolated local fixture only: Feedback board, reports intentionally unavailable until enabled. */
public class FeedbackRuntimeTest extends InstrumentationTestCase {
  Activity activity;
  View find(View view,String label){
    if(view instanceof TextView&&((TextView)view).getText().toString().startsWith(label))return view;
    if(view instanceof ViewGroup){ViewGroup group=(ViewGroup)view;for(int i=0;i<group.getChildCount();i++){View hit=find(group.getChildAt(i),label);if(hit!=null)return hit;}}
    return null;
  }
  WebView web(View view){
    if(view instanceof WebView)return (WebView)view;
    if(view instanceof ViewGroup){ViewGroup group=(ViewGroup)view;for(int i=0;i<group.getChildCount();i++){WebView hit=web(group.getChildAt(i));if(hit!=null)return hit;}}
    return null;
  }
  void click(String label)throws Exception{
    AtomicReference<View> hit=new AtomicReference<>();
    for(int i=0;i<120;i++){getInstrumentation().runOnMainSync(()->hit.set(find(activity.getWindow().getDecorView(),label)));if(hit.get()!=null)break;Thread.sleep(250);}
    assertNotNull(label,hit.get());getInstrumentation().runOnMainSync(()->hit.get().performClick());
  }
  WebView rendered()throws Exception{
    AtomicReference<WebView> value=new AtomicReference<>();
    for(int i=0;i<160;i++){getInstrumentation().runOnMainSync(()->{try{java.lang.reflect.Field field=activity.getClass().getDeclaredField("displayedPage");field.setAccessible(true);if(field.get(activity)!=null)value.set(web(activity.getWindow().getDecorView()));}catch(Exception e){throw new RuntimeException(e);}});if(value.get()!=null)return value.get();Thread.sleep(250);}
    fail("Managed app rendered");return null;
  }
  JSONObject status(String path,String method)throws Exception{
    HttpsURLConnection connection=(HttpsURLConnection)new java.net.URL("https://localhost"+path).openConnection();
    connection.setRequestMethod(method);connection.setConnectTimeout(5000);connection.setReadTimeout(5000);
    if(method.equals("POST")){connection.setDoOutput(true);connection.setFixedLengthStreamingMode(0);}
    try{assertEquals(200,connection.getResponseCode());return new JSONObject(new String(connection.getInputStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8));}finally{connection.disconnect();}
  }
  public void testRapidHomeAndActivityRestartRetainReportsAndSaves()throws Exception{
    Intent intent=new Intent(getInstrumentation().getTargetContext(),Class.forName("com.vibedash.runtime.MainActivity"));intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    activity=getInstrumentation().startActivitySync(intent);
    click("Feedback board");
    WebView board=rendered();
    AtomicReference<String> saved=new AtomicReference<>();
    getInstrumentation().runOnMainSync(()->board.evaluateJavascript("document.getElementById('count').click();document.getElementById('count').textContent",saved::set));
    for(int i=0;i<40&&saved.get()==null;i++)Thread.sleep(50);
    assertEquals("\"1\"",saved.get());
    click("Home");
    getInstrumentation().runOnMainSync(()->activity.finish());
    activity=getInstrumentation().startActivitySync(intent);
    Thread.sleep(1500);
    boolean pending=false;
    for(Object value:getInstrumentation().getTargetContext().getSharedPreferences("assignments",0).getAll().values())if(value instanceof String&&((String)value).contains("\"status\":\"active\""))pending=true;
    assertTrue("Active acknowledgement survives Home and activity restart while reports fail",pending);
    status("/test/allow-reports","POST");
    JSONObject report=null;
    for(int i=0;i<100;i++){report=status("/test/status","GET");if(report.getJSONObject("deployment").getString("status").equals("active"))break;Thread.sleep(300);}
    assertEquals("active",report.getJSONObject("deployment").getString("status"));
    assertTrue(report.getJSONObject("deployment").getJSONObject("readiness").getJSONObject("stages").has("verified"));
    assertEquals("home",report.getJSONObject("health").getJSONObject("surface").getString("mode"));
    click("Feedback board");WebView restored=rendered();
    saved.set(null);getInstrumentation().runOnMainSync(()->restored.evaluateJavascript("document.getElementById('count').textContent",saved::set));
    for(int i=0;i<40&&saved.get()==null;i++)Thread.sleep(50);
    assertEquals("\"1\"",saved.get());click("Home");
  }
}
