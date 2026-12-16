package com.vibedash.runtime;
import android.app.Activity;
import android.content.Intent;
import android.test.InstrumentationTestCase;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.TextView;
import java.util.concurrent.atomic.AtomicReference;

/** Run against the isolated fixture: one protected tile and synthetic PIN 617392. */
public class LauncherRuntimeTest extends InstrumentationTestCase {
  Activity activity;
  View find(View v,String text) {
    if(v instanceof TextView && ((TextView)v).getText().toString().startsWith(text)) return v;
    if(v instanceof ViewGroup){ ViewGroup g=(ViewGroup)v; for(int i=0;i<g.getChildCount();i++){ View hit=find(g.getChildAt(i),text); if(hit!=null)return hit; } }
    return null;
  }
  WebView web(View v) {
    if(v instanceof WebView)return (WebView)v;
    if(v instanceof ViewGroup){ ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++){WebView hit=web(g.getChildAt(i));if(hit!=null)return hit;}}
    return null;
  }
  View root() {return activity.getWindow().getDecorView();}
  View dialogRoot() throws Exception {
    java.lang.reflect.Field f=activity.getClass().getDeclaredField("family");f.setAccessible(true);Object family=f.get(activity);
    java.lang.reflect.Method m=family.getClass().getMethod("getDialog");android.app.AlertDialog d=(android.app.AlertDialog)m.invoke(family);
    return d==null?null:d.getWindow().getDecorView();
  }
  void click(String label,boolean dialog) throws Exception {
    AtomicReference<View> hit=new AtomicReference<>();
    getInstrumentation().runOnMainSync(()->{try{View r=dialog?dialogRoot():root();if(r!=null)hit.set(find(r,label));}catch(Exception e){throw new RuntimeException(e);}});
    assertNotNull("Button "+label,hit.get());getInstrumentation().runOnMainSync(()->{
      View target=hit.get();
      while(!target.isClickable() && target.getParent() instanceof View)target=(View)target.getParent();
      target.performClick();
    });
  }
  void launch() throws Exception {
    Intent i=new Intent(getInstrumentation().getTargetContext(),Class.forName("com.vibedash.runtime.MainActivity"));i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    activity=getInstrumentation().startActivitySync(i);
  }
  void home() throws Exception {
    AtomicReference<View> hit=new AtomicReference<>();
    for(int i=0;i<80;i++){getInstrumentation().runOnMainSync(()->hit.set(find(root(),"Protected breakfast")));if(hit.get()!=null)return;Thread.sleep(250);}
    fail("Home must show protected tile");
  }
  void noWeb() {getInstrumentation().runOnMainSync(()->assertNull("Protected content is not instantiated",web(root())));}
  public void testNativePinRelocksAndRestarts() throws Exception {
    android.content.SharedPreferences prefs=getInstrumentation().getTargetContext().getSharedPreferences("family_launcher",0);
    android.content.SharedPreferences.Editor reset=prefs.edit();
    for(String key:prefs.getAll().keySet())if(key.endsWith(":failures")||key.endsWith(":until"))reset.remove(key);
    reset.commit();
    launch();home();noWeb();click("Protected breakfast",false);
    for(char c:"000000".toCharArray())click(String.valueOf(c),true);
    Thread.sleep(1500);noWeb();
    AtomicReference<View> incorrect=new AtomicReference<>();
    getInstrumentation().runOnMainSync(()->{try{incorrect.set(find(dialogRoot(),"Incorrect PIN"));}catch(Exception e){throw new RuntimeException(e);}});
    assertNotNull("Wrong PIN rejected",incorrect.get());
    for(char c:"617392".toCharArray())click(String.valueOf(c),true);
    AtomicReference<WebView> loaded=new AtomicReference<>();
    for(int i=0;i<80;i++){getInstrumentation().runOnMainSync(()->loaded.set(web(root())));if(loaded.get()!=null)break;Thread.sleep(250);}
    assertNotNull("Correct PIN opens app",loaded.get());Thread.sleep(1500);
    click("Home",false);home();noWeb();click("Protected breakfast",false);
    getInstrumentation().runOnMainSync(()->{try{assertNotNull("Home relocks",dialogRoot());}catch(Exception e){throw new RuntimeException(e);}});
    getInstrumentation().runOnMainSync(()->activity.finish());Thread.sleep(500);
    launch();home();noWeb();click("Protected breakfast",false);
    getInstrumentation().runOnMainSync(()->{try{assertNotNull("Restart relocks",dialogRoot());}catch(Exception e){throw new RuntimeException(e);}});
    for(int attempt=0;attempt<5;attempt++) {
      for(char c:"000000".toCharArray())click(String.valueOf(c),true);
      Thread.sleep(2000);
    }
    AtomicReference<View> cooldown=new AtomicReference<>();
    getInstrumentation().runOnMainSync(()->{try{cooldown.set(find(dialogRoot(),"Try again in"));}catch(Exception e){throw new RuntimeException(e);}});
    assertNotNull("Five failures trigger cooldown",cooldown.get());
    getInstrumentation().runOnMainSync(()->activity.finish());Thread.sleep(500);
    launch();home();click("Protected breakfast",false);
    getInstrumentation().runOnMainSync(()->{try{assertNotNull("Cooldown survives restart",find(dialogRoot(),"Try again in"));}catch(Exception e){throw new RuntimeException(e);}});
    noWeb();
    getInstrumentation().runOnMainSync(()->activity.finish());
  }
}
