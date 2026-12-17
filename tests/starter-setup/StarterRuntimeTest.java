package com.vibedash.runtime;
import android.app.Activity;
import android.content.Intent;
import android.os.SystemClock;
import android.test.InstrumentationTestCase;
import android.test.InstrumentationTestRunner;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.TextView;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;

/** Opt-in, isolated-package tests. Never targets the household installation. */
public class StarterRuntimeTest extends InstrumentationTestCase {
  private WebView web(View v) {
    if(v instanceof WebView)return (WebView)v;
    if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++){WebView w=web(g.getChildAt(i));if(w!=null)return w;}}
    return null;
  }
  private View text(View v,String title){
    if(v instanceof TextView && title.contentEquals(((TextView)v).getText()))return v;
    if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++){View x=text(g.getChildAt(i),title);if(x!=null)return x;}}
    return null;
  }
  private String eval(WebView w,String script)throws Exception{
    AtomicReference<String> result=new AtomicReference<>();CountDownLatch done=new CountDownLatch(1);
    getInstrumentation().runOnMainSync(()->w.evaluateJavascript(script,value->{result.set(value);done.countDown();}));
    assertTrue("JS callback",done.await(5,TimeUnit.SECONDS));return result.get();
  }
  private void pointer(float x,float y){
    long now=SystemClock.uptimeMillis();MotionEvent down=MotionEvent.obtain(now,now,MotionEvent.ACTION_DOWN,x,y,0);MotionEvent up=MotionEvent.obtain(now,now+80,MotionEvent.ACTION_UP,x,y,0);
    getInstrumentation().sendPointerSync(down);getInstrumentation().sendPointerSync(up);down.recycle();up.recycle();getInstrumentation().waitForIdleSync();
  }
  private void tap(WebView w,String selector)throws Exception{
    JSONArray point=new JSONArray(eval(w,"(()=>{const e=document.querySelector("+quote(selector)+");if(!e)return null;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2,innerWidth];})()"));
    int[] xy=new int[2];AtomicReference<Float> scale=new AtomicReference<>();getInstrumentation().runOnMainSync(()->{w.getLocationOnScreen(xy);scale.set(w.getWidth()/(float)point.optDouble(2));});
    pointer(xy[0]+(float)point.getDouble(0)*scale.get(),xy[1]+(float)point.getDouble(1)*scale.get());
  }
  private String quote(String value){return org.json.JSONObject.quote(value);}
  public void testStarterTouchAndSavedState()throws Exception{
    String key=((InstrumentationTestRunner)getInstrumentation()).getArguments().getString("starter","art");
    boolean restore="restore".equals(((InstrumentationTestRunner)getInstrumentation()).getArguments().getString("stage","exercise"));
    String title=key.equals("arcade")?"Dinosaur Breakfast":key.equals("counting")?"Counting Garden":key.equals("today")?"Today Board":"Calm Art";
    Intent intent=new Intent(getInstrumentation().getTargetContext(),Class.forName("com.vibedash.runtime.MainActivity"));intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    Activity activity=getInstrumentation().startActivitySync(intent);AtomicReference<WebView> found=new AtomicReference<>();
    for(int i=0;i<100;i++){
      AtomicReference<View> tile=new AtomicReference<>();getInstrumentation().runOnMainSync(()->{found.set(web(activity.getWindow().getDecorView()));if(found.get()==null)tile.set(text(activity.getWindow().getDecorView(),title));});
      if(found.get()!=null && eval(found.get(),"document.title").contains(title))break;
      if(tile.get()!=null){int[] xy=new int[2];int[] wh=new int[2];getInstrumentation().runOnMainSync(()->{tile.get().getLocationOnScreen(xy);wh[0]=tile.get().getWidth();wh[1]=tile.get().getHeight();});pointer(xy[0]+wh[0]/2f,xy[1]+wh[1]/2f);}
      SystemClock.sleep(250);
    }
    WebView w=found.get();assertNotNull("Starter WebView",w);assertTrue("Expected starter",eval(w,"document.title").contains(title));assertTrue("Isolated local origin",eval(w,"location.hostname").contains(".invalid"));
    if(key.equals("art")){
      if(!restore)tap(w,"[data-palette=blue]");
      assertEquals("Palette selected","\"true\"",eval(w,"document.querySelector('[data-palette=blue]').getAttribute('aria-pressed')"));
    }else if(key.equals("today")){
      if(!restore){eval(w,"(()=>{const e=document.getElementById('focus');e.value='Read together';e.dispatchEvent(new Event('input',{bubbles:true}));return true;})()");tap(w,"[data-task='0']");}
      assertEquals("Focus restored","\"Read together\"",eval(w,"document.getElementById('focus').value"));
      assertEquals("Checklist saved","\"true\"",eval(w,"document.querySelector('[data-task=\"0\"]').getAttribute('aria-pressed')"));
    }else if(key.equals("counting")){
      if(!restore){tap(w,"#answers button");if(!eval(w,"document.getElementById('next').hidden").equals("false"))tap(w,"#answers button:nth-child(2)");if(!eval(w,"document.getElementById('next').hidden").equals("false"))tap(w,"#answers button:nth-child(3)");tap(w,"#next");}
      assertTrue("Second garden restored",eval(w,"document.getElementById('round').textContent").contains("2 OF 5")||eval(w,"document.getElementById('round').textContent").contains("2 of 5"));
    }else{
      if(!restore){tap(w,"#start");tap(w,"[data-shape=circle]");tap(w,"#next");tap(w,"[data-shape=triangle]");}
      assertTrue("Second round saved",eval(w,"document.getElementById('progress').textContent").contains("2 of 3"));
      assertTrue("Answered state saved",eval(w,"localStorage.getItem('wonderframed-starter-v1')").contains("answered"));
    }
    assertFalse("State persisted", "null".equals(eval(w,"localStorage.getItem('wonderframed-starter-v1')")));
    SystemClock.sleep(1200);
  }
}
