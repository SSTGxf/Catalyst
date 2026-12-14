package com.catalyst.mobile;
import android.content.ContentResolver;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import java.io.*;
import java.util.*;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

final class ProjectScan {
    static final int MAX_ENTRIES=10000, MAX_SHADER=512*1024;
    static final long MAX_ZIP=64L*1024*1024;
    final byte[] expected;
    final Set<String> paths=new HashSet<>();
    final Set<String> visited=new HashSet<>();
    final List<String> examples=new ArrayList<>();
    int files, shaders, cpp, python, matching, possible;
    String shaderPath;
    ProjectScan(byte[] expected){this.expected=expected;}
    static byte[] read(InputStream in,int max)throws IOException{
        if(in==null)throw new IOException("Source unavailable");
        try(InputStream source=in;ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buf=new byte[8192];int n;while((n=source.read(buf))!=-1){
                if(out.size()+n>max)throw new IOException("File exceeds limit");out.write(buf,0,n);
            }return out.toByteArray();
        }
    }
    static void validPath(String p)throws IOException{
        if(p.isEmpty()||p.length()>512||p.startsWith("/")||p.contains("\\")||p.contains(":"))throw new IOException("Invalid source path");
        for(String part:p.split("/",-1))if(part.isEmpty()||part.equals(".")||part.equals("..")||part.equalsIgnoreCase(".git"))throw new IOException("Unsafe source path");
        for(int i=0;i<p.length();i++)if(Character.isISOControl(p.charAt(i)))throw new IOException("Unsafe path characters");
    }
    void note(String path,byte[] shader)throws IOException{
        validPath(path);
        if(!paths.add(path.toLowerCase(Locale.ROOT))||paths.size()>MAX_ENTRIES)throw new IOException("Duplicate or oversized source catalog");
        files++;
        if(path.endsWith(".comp")||path.endsWith(".glsl"))shaders++;
        if(path.endsWith(".cpp")||path.endsWith(".h")||path.endsWith(".c"))cpp++;
        if(path.endsWith(".py"))python++;
        if(examples.size()<12)examples.add(path);
        if(path.equals("gemm_tuned.comp")||path.endsWith("/gemm_tuned.comp")){
            possible++;
            if(Arrays.equals(expected,shader)&&path.matches("[A-Za-z0-9_./-]+")){
                matching++;shaderPath=path;
            }
        }
    }
    boolean supported(){return possible==1&&matching==1;}
    String description(){return files+" files • "+shaders+" shaders • "+cpp+" C/C++ • "+python+" Python\n"+
        (supported()?"Exact supported GEMM shader: "+shaderPath+"\n6 reviewed shared-memory variants available.":"No unique byte-identical supported shader. Inventory only; no project patch.")+
        "\n\n"+String.join("\n",examples);}
    void folder(ContentResolver resolver,Uri root)throws IOException{
        String id=DocumentsContract.getTreeDocumentId(root);
        walk(resolver,root,id,"",0);
    }
    void walk(ContentResolver resolver,Uri root,String id,String prefix,int depth)throws IOException{
        if(Thread.currentThread().isInterrupted())throw new IOException("Cancelled");
        if(depth>24||!visited.add(id)||visited.size()>MAX_ENTRIES)throw new IOException("Folder recursion limit");
        Uri children=DocumentsContract.buildChildDocumentsUriUsingTree(root,id);
        String[] cols={DocumentsContract.Document.COLUMN_DOCUMENT_ID,DocumentsContract.Document.COLUMN_DISPLAY_NAME,DocumentsContract.Document.COLUMN_MIME_TYPE};
        try(Cursor cur=resolver.query(children,cols,null,null,null)){
            if(cur==null)throw new IOException("Cannot list folder");
            while(cur.moveToNext()){
                String child=cur.getString(0),name=cur.getString(1),mime=cur.getString(2);
                if(name==null||name.contains("/"))throw new IOException("Invalid filename");
                if(DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)&&
                    Arrays.asList(".git",".gradle","build","dist","node_modules","__pycache__").contains(name))continue;
                String path=prefix+name;validPath(path);
                if(DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)){walk(resolver,root,child,path+"/",depth+1);continue;}
                byte[] bytes=null;
                if(name.equals("gemm_tuned.comp")){
                    Uri item=DocumentsContract.buildDocumentUriUsingTree(root,child);
                    bytes=read(resolver.openInputStream(item),MAX_SHADER);
                }
                note(path,bytes);
            }
        }
    }
    void zip(InputStream raw)throws IOException{
        if(raw==null)throw new IOException("ZIP unavailable");
        long total=0;int entries=0;Set<String> all=new HashSet<>();
        try(ZipInputStream z=new ZipInputStream(new BufferedInputStream(raw))){
            ZipEntry e;byte[] buf=new byte[8192];
            while((e=z.getNextEntry())!=null){
                if(Thread.currentThread().isInterrupted())throw new IOException("Cancelled");
                if(++entries>MAX_ENTRIES)throw new IOException("ZIP entry limit");
                String p=e.getName();if(e.isDirectory()&&p.endsWith("/"))p=p.substring(0,p.length()-1);
                validPath(p);
                if(!all.add(p.toLowerCase(Locale.ROOT)))throw new IOException("Duplicate ZIP entry");
                boolean inspect=!e.isDirectory()&&(p.equals("gemm_tuned.comp")||p.endsWith("/gemm_tuned.comp"));
                ByteArrayOutputStream out=inspect?new ByteArrayOutputStream():null;
                int n;while((n=z.read(buf))!=-1){
                    total+=n;if(total>MAX_ZIP)throw new IOException("ZIP expanded data exceeds 64 MiB");
                    if(out!=null){if(out.size()+n>MAX_SHADER)throw new IOException("Shader too large");out.write(buf,0,n);}
                }
                z.closeEntry();
                if(!e.isDirectory())note(p,out==null?null:out.toByteArray());
            }
            if(entries==0)throw new IOException("Empty or invalid ZIP");
        }
        // Strip a sole archive root only when every file shares that root.
        if(supported()&&shaderPath.contains("/")){
            String root=shaderPath.substring(0,shaderPath.indexOf('/')+1);
            boolean common=true;for(String p:paths)if(!p.startsWith(root.toLowerCase(Locale.ROOT))){common=false;break;}
            if(common&&!root.equals("shaders/"))shaderPath=shaderPath.substring(root.length());
        }
    }
}
