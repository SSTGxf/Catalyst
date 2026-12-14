package com.catalyst.mobile;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.*;
import android.graphics.Color;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final String VERSION="0.1.0-alpha";
    private static final String[] VARIANTS={"sa16","sa18","sa20","sb32","sb34","sb36"};
    private static final int FOLDER=1,ZIP=2,REPORT=3,PATCH=4;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final ArrayList<Button> buttons=new ArrayList<>();
    private TextView hardware,project,log,status;
    private Button reportButton,patchButton;
    private volatile boolean destroyed, foreground;
    private boolean busy;
    private ProjectScan scan;
    private byte[] reference;
    private String report,patch;
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private TextView text(LinearLayout parent,String s,int size,int color){
        TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);t.setPadding(dp(2),dp(6),dp(2),dp(6));t.setTextIsSelectable(true);parent.addView(t);return t;
    }
    private Button button(LinearLayout parent,String name,Runnable action){
        Button b=new Button(this);b.setText(name);b.setAllCaps(false);b.setOnClickListener(v->action.run());parent.addView(b);buttons.add(b);return b;
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);scroll.setBackgroundColor(Color.rgb(18,20,24));
        LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setPadding(dp(18),dp(18),dp(18),dp(24));scroll.addView(root);
        if(Build.VERSION.SDK_INT>=35)root.setOnApplyWindowInsetsListener((v,insets)->{
            android.graphics.Insets bars=insets.getInsets(WindowInsets.Type.systemBars());
            v.setPadding(dp(18)+bars.left,dp(18)+bars.top,dp(18)+bars.right,dp(24)+bars.bottom);return insets;
        });
        setContentView(scroll);
        int orange=0xffff9551,white=0xffe5e7eb,muted=0xffa8afb8;
        text(root,"CATALYST  /  MOBILE",24,orange);text(root,"ARM64 native • "+VERSION,13,muted);
        status=text(root,"Ready — foreground testing only",14,orange);
        text(root,"HARDWARE",16,orange);hardware=text(root,"Inspecting device…",13,white);
        button(root,"Refresh hardware",()->work(()->refreshHardware()));
        button(root,"Run native CPU benchmark",()->work(()->{JSONObject r=checked(NativeBridge.cpu());r.put("kind","native_cpu");r.put("device",device());publishReport(r,null);append("CPU result: "+r.toString());}));
        text(root,"PROJECT DISCOVERY",16,orange);project=text(root,"No source selected. Bundled GEMM laboratory is available.",13,white);
        button(root,"Import source folder",()->pick(FOLDER));button(root,"Import ZIP",()->pick(ZIP));
        text(root,"OPTIMIZER",16,orange);
        text(root,"Six FP32 GEMM padding variants; 5% minimum gain, 5% relative MAD, 80% paired wins. Independent confirmation. GPU timestamps only.",13,muted);
        button(root,"Run Vulkan optimization",()->new android.app.AlertDialog.Builder(this).setTitle("Run native Vulkan experiment?")
            .setMessage("Keep the app foreground and the phone cool. Only packaged, reviewed shaders execute; imported code is never executed. No source files are changed.")
            .setPositiveButton("Run",(d,w)->work(()->optimize())).setNegativeButton("Cancel",null).show());
        reportButton=button(root,"Export JSON report",()->save(REPORT,"catalyst-mobile-report.json","application/json"));
        patchButton=button(root,"Export reviewed shader patch",()->save(PATCH,"catalyst-mobile.patch","text/plain"));
        text(root,"EXPERIMENT LOG",16,orange);log=text(root,"",12,white);
        try{reference=asset("gemm_tuned.comp");}catch(Exception e){append(e.toString());}
        try{report=new String(ProjectScan.read(openFileInput("latest-report.json"),4*1024*1024),StandardCharsets.UTF_8);}catch(IOException ignored){}
        updateButtons();work(()->refreshHardware());
    }
    private byte[] asset(String name)throws IOException{return ProjectScan.read(getAssets().open(name),1024*1024);}
    private void updateButtons(){
        for(Button b:buttons)b.setEnabled(!busy);
        reportButton.setEnabled(!busy&&report!=null);patchButton.setEnabled(!busy&&patch!=null);
    }
    private void append(String s){runOnUiThread(()->{if(!destroyed){String old=log.getText().toString();if(old.length()>24000)old=old.substring(old.length()-18000);log.setText(old+s+"\n");}});}
    private void work(Task task){
        if(busy||destroyed)return;busy=true;updateButtons();status.setText("Running…");getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        worker.execute(()->{
            String result="Ready";
            try{task.run();}catch(Throwable e){result="Failed — see log";append(e.getClass().getSimpleName()+": "+e.getMessage());}
            final String end=result;runOnUiThread(()->{if(!destroyed){busy=false;status.setText(end);getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);updateButtons();}});
        });
    }
    interface Task{void run()throws Exception;}
    private JSONObject checked(String s)throws JSONException{JSONObject j=new JSONObject(s);if(j.has("error"))throw new IllegalStateException(j.getString("error"));return j;}
    private int thermal(){
        if(Build.VERSION.SDK_INT<29)return -1;
        PowerManager p=(PowerManager)getSystemService(POWER_SERVICE);return p==null?-1:p.getCurrentThermalStatus();
    }
    private void guard(){if(destroyed||!foreground||Thread.currentThread().isInterrupted())throw new IllegalStateException("Cancelled");
        if(thermal()>=PowerManager.THERMAL_STATUS_SEVERE)throw new IllegalStateException("Thermal status severe or above. Allow the phone to cool.");}
    private JSONObject device()throws JSONException{
        ActivityManager am=(ActivityManager)getSystemService(ACTIVITY_SERVICE);ActivityManager.MemoryInfo m=new ActivityManager.MemoryInfo();am.getMemoryInfo(m);
        JSONObject j=new JSONObject();j.put("model",Build.MANUFACTURER+" "+Build.MODEL);j.put("soc",Build.VERSION.SDK_INT>=31?Build.SOC_MODEL:Build.HARDWARE);
        j.put("abis",new JSONArray(Arrays.asList(Build.SUPPORTED_ABIS)));j.put("cores",Runtime.getRuntime().availableProcessors());j.put("android_api",Build.VERSION.SDK_INT);
        j.put("total_ram_bytes",m.totalMem);j.put("available_ram_bytes",m.availMem);j.put("thermal_status",thermal());return j;
    }
    private void refreshHardware()throws Exception{
        JSONObject d=device();JSONObject gpu=new JSONObject(NativeBridge.gpuInfo());d.put("vulkan",gpu);
        runOnUiThread(()->{if(!destroyed)hardware.setText(d.toString());});
    }
    private void pick(int type){
        Intent i=new Intent(type==FOLDER?Intent.ACTION_OPEN_DOCUMENT_TREE:Intent.ACTION_OPEN_DOCUMENT);
        if(type==ZIP){i.setType("application/zip");i.addCategory(Intent.CATEGORY_OPENABLE);}
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);startActivityForResult(i,type);
    }
    private void save(int type,String name,String mime){Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT);i.setType(mime);i.addCategory(Intent.CATEGORY_OPENABLE);i.putExtra(Intent.EXTRA_TITLE,name);startActivityForResult(i,type);}
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(result!=RESULT_OK||data==null||data.getData()==null)return;Uri uri=data.getData();
        if(request==FOLDER||request==ZIP){
            scan=null;patch=null;project.setText("Scanning selected source…");updateButtons();
            work(()->{if(reference==null)throw new IOException("Reference shader missing");ProjectScan p=new ProjectScan(reference);
                try{if(request==FOLDER)p.folder(getContentResolver(),uri);else p.zip(getContentResolver().openInputStream(uri));}
                catch(Exception e){runOnUiThread(()->{if(!destroyed)project.setText("Import failed — see log");});throw e;}
                scan=p;runOnUiThread(()->{if(!destroyed)project.setText(p.description());});
            });
        }else if(request==REPORT||request==PATCH){
            String value=request==REPORT?report:patch;
            if(value!=null)work(()->{try(OutputStream out=getContentResolver().openOutputStream(uri,"wt")){if(out==null)throw new IOException("Cannot open destination");out.write(value.getBytes(StandardCharsets.UTF_8));}append("Export complete.");});
        }
    }
    private static double[] values(JSONArray a)throws JSONException{double[] x=new double[a.length()];for(int i=0;i<x.length;i++)x[i]=a.getDouble(i);return x;}
    private static String digest(byte[] data)throws Exception{StringBuilder b=new StringBuilder();for(byte x:MessageDigest.getInstance("SHA-256").digest(data))b.append(String.format(Locale.ROOT,"%02x",x&255));return b.toString();}
    private static String identity(JSONObject device)throws JSONException{
        return device.getString("name")+"|"+device.getLong("vendor_id")+"|"+device.getLong("device_id")+"|"+device.getLong("driver_version")+"|"+device.getLong("api_version")+"|"+device.getInt("queue_family")+"|"+device.getInt("timestamp_bits")+"|"+device.getDouble("timestamp_period_ns");
    }
    private String pinnedDevice;
    private TimingPolicy.Result trial(byte[] base,byte[] variant,int samples,JSONArray evidence)throws Exception{
        guard();int before=thermal();JSONObject r=checked(NativeBridge.trial(base,variant,samples));guard();
        if(!r.getBoolean("correctness"))throw new IllegalStateException("Correctness failed");
        String id=identity(r.getJSONObject("device"));
        if(pinnedDevice==null)pinnedDevice=id;else if(!pinnedDevice.equals(id))throw new IllegalStateException("Vulkan device or driver changed");
        TimingPolicy.Result t=new TimingPolicy.Result(values(r.getJSONArray("baseline_ns")),values(r.getJSONArray("candidate_ns")));
        r.put("samples",samples);r.put("gain_percent",t.gain);r.put("relative_mad",t.noise);r.put("win_fraction",t.wins);r.put("decision",t.decision);r.put("thermal_before",before);r.put("thermal_after",thermal());evidence.put(r);
        return t;
    }
    private TimingPolicy.Result phase(byte[] b,byte[] c,JSONArray evidence)throws Exception{
        TimingPolicy.Result t=trial(b,c,5,evidence);if(t.retry())t=trial(b,c,9,evidence);return t;
    }
    private void optimize()throws Exception{
        report=null;patch=null;pinnedDevice=null;
        byte[] baseline=asset("shaders/baseline.comp.spv");
        JSONObject result=new JSONObject();result.put("kind","vulkan_gemm_search");result.put("version",VERSION);result.put("device",device());result.put("workload","BioCompute GEMM tile32 FP32; three edge-shape checks plus 256x256x256");
        result.put("shader_sha256",digest(reference));result.put("project_shader_match",scan!=null&&scan.supported());
        if(scan!=null&&scan.supported())result.put("project_shader_path",scan.shaderPath);
        JSONArray rows=new JSONArray();result.put("candidates",rows);String winner=null;double best=0;boolean complete=false;
        try{
            for(String variant:VARIANTS){
                guard();append("Testing "+variant+"…");
                JSONObject row=new JSONObject();row.put("variant",variant);rows.put(row);
                JSONArray initial=new JSONArray();row.put("initial",initial);byte[] shader=asset("shaders/"+variant+".comp.spv");
                TimingPolicy.Result a=phase(baseline,shader,initial);
                row.put("decision",a.decision);
                if(a.decision.equals("promising")){
                    JSONArray confirmation=new JSONArray();row.put("confirmation",confirmation);
                    TimingPolicy.Result c=phase(baseline,shader,confirmation);
                    double drift=Math.abs(c.baseline/a.baseline-1)*100;
                    double conservative=Math.min(a.gain,c.gain);
                    boolean approve=c.decision.equals("promising")&&drift<=10;
                    row.put("baseline_drift_percent",drift);row.put("decision",approve?"review_required":"not_reproduced");
                    row.put("conservative_gain_percent",conservative);
                    if(approve&&conservative>best){best=conservative;winner=variant;}
                }
                append(variant+": "+row.getString("decision")+" / "+String.format(Locale.ROOT,"%.2f%%",a.gain));
            }
            complete=true;
        }catch(Exception ex){result.put("error",ex.toString());append("Search stopped: "+ex.getMessage());}
        result.put("complete",complete);result.put("best_variant",complete&&winner!=null?winner:JSONObject.NULL);result.put("conservative_gain_percent",complete?best:0);
        String diff=complete&&winner!=null&&scan!=null&&scan.supported()?makePatch(scan.shaderPath,winner):null;
        result.put("patch_available",diff!=null);result.put("limitation","FP32 standalone workload, no full-project build/test or statistical proof; patch requires review and host integration testing.");
        publishReport(result,diff);
        append(complete?(winner==null?"Completed: no independently confirmed gain.":"Review candidate "+winner+" — "+String.format(Locale.ROOT,"%.2f%%",best)):"Incomplete: report retained, no patch.");
    }
    private String makePatch(String path,String variant){
        String original=new String(reference,StandardCharsets.UTF_8);
        String old=variant.startsWith("sa")?"shared float sa[TILE_M][17];":"shared float sb[16][33];";
        String replacement=old.replace(variant.startsWith("sa")?"[17]":"[33]","["+variant.substring(2)+"]");
        String[] lines=original.split("\n",-1);int line=-1;for(int i=0;i<lines.length;i++)if(lines[i].equals(old)){if(line!=-1)throw new IllegalStateException("Ambiguous patch");line=i;}
        if(line<0)throw new IllegalStateException("Patch context missing");
        int begin=Math.max(0,line-3),end=Math.min(lines.length-1,line+4);
        StringBuilder diff=new StringBuilder("diff --git a/"+path+" b/"+path+"\n--- a/"+path+"\n+++ b/"+path+"\n@@ -"+(begin+1)+","+(end-begin)+" +"+(begin+1)+","+(end-begin)+" @@\n");
        for(int i=begin;i<end;i++){if(i==line)diff.append("-").append(old).append("\n+").append(replacement).append("\n");else diff.append(" ").append(lines[i]).append("\n");}
        return diff.toString();
    }
    private void publishReport(JSONObject r,String diff)throws Exception{
        r.put("version",VERSION);r.put("timestamp_ms",System.currentTimeMillis());String value=r.toString(2);
        try(FileOutputStream out=openFileOutput("latest-report.json",MODE_PRIVATE)){out.write(value.getBytes(StandardCharsets.UTF_8));}
        report=value;patch=diff;
    }
    @Override protected void onStart(){super.onStart();foreground=true;}
    @Override protected void onStop(){foreground=false;super.onStop();}
    @Override protected void onDestroy(){destroyed=true;worker.shutdownNow();super.onDestroy();}
}
