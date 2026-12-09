package com.vibedash.runtime;
import android.app.Activity;
import android.content.Intent;
import android.test.InstrumentationTestCase;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
public class ManagedRuntimeTest extends InstrumentationTestCase {
  private WebView find(View v) {
    if(v instanceof WebView) return (WebView)v;
    if(v instanceof ViewGroup) { ViewGroup g=(ViewGroup)v; for(int i=0;i<g.getChildCount();i++){WebView w=find(g.getChildAt(i));if(w!=null)return w;} }
    return null;
  }
  private String eval(WebView view,String source) throws Exception {
    final AtomicReference<String> value=new AtomicReference<>(); final CountDownLatch done=new CountDownLatch(1);
    getInstrumentation().runOnMainSync(()->view.evaluateJavascript(source,r->{value.set(r);done.countDown();}));
    assertTrue("JavaScript callback",done.await(5,TimeUnit.SECONDS));return value.get();
  }
  public void testTouchStorageAndIsolation() throws Exception {
    Intent intent=new Intent(getInstrumentation().getTargetContext(),Class.forName("com.vibedash.runtime.MainActivity"));
    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    Activity activity=getInstrumentation().startActivitySync(intent);
    final AtomicReference<WebView> found=new AtomicReference<>(); String text="";
    for(int i=0;i<60;i++){
      getInstrumentation().runOnMainSync(()->found.set(find(activity.getWindow().getDecorView())));
      if(found.get()!=null){text=eval(found.get(),"document.body ? document.body.innerText : ''");if(text.contains("PASS: network blocked"))break;}
      Thread.sleep(250);
    }
    assertTrue("App loaded and network blocked: "+text,text.contains("PASS: network blocked"));
    assertTrue("Isolated local app origin",eval(found.get(),"location.hostname").contains(".invalid"));
    assertEquals("WebRTC removed before user code", "\"undefined\"", eval(found.get(),"typeof RTCPeerConnection"));
    assertEquals("Networking constructor cannot be restored", "false", eval(found.get(),"Object.getOwnPropertyDescriptor(window,'RTCPeerConnection').configurable"));
    eval(found.get(),"location.href='https://localhost/should-never-arrive'; true");
    assertTrue("Navigation remains isolated",eval(found.get(),"location.hostname").contains(".invalid"));
    String before=eval(found.get(),"localStorage.getItem('score') || '0'");
    eval(found.get(),"document.getElementById('tap').click()");
    String after=eval(found.get(),"localStorage.getItem('score')");
    assertEquals(Integer.parseInt(new JSONArray("["+before+"]").getString(0))+1,Integer.parseInt(new JSONArray("["+after+"]").getString(0)));
    assertEquals("No registry credential in document", "true", eval(found.get(),"!document.cookie.includes('vibedash')"));
    assertEquals("No filesystem access", "false", eval(found.get(),"location.protocol === 'file:'"));
  }
}
