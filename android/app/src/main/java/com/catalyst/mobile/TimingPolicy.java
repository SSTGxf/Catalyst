package com.catalyst.mobile;

import java.util.Arrays;

final class TimingPolicy {
    static final double MAX_MAD=.05, MIN_WIN=.8, MIN_GAIN=5.0;
    static double median(double[] values) {
        if(values.length==0) throw new IllegalArgumentException("Empty series");
        double[] x=values.clone();
        for(double v:x) if(!Double.isFinite(v)||v<=0) throw new IllegalArgumentException("Invalid timing");
        Arrays.sort(x); int n=x.length;
        return n%2==1?x[n/2]:(x[n/2-1]+x[n/2])/2;
    }
    static double mad(double[] x,double m){
        double[] d=new double[x.length];for(int i=0;i<x.length;i++)d[i]=Math.abs(x[i]-m);
        Arrays.sort(d);int n=d.length;
        return (n%2==1?d[n/2]:(d[n/2-1]+d[n/2])/2)/m;
    }
    static final class Result {
        final double baseline,candidate,gain,noise,wins;
        final String decision;
        Result(double[] b,double[] c){
            if(b.length!=c.length||b.length<5)throw new IllegalArgumentException("Invalid paired series");
            baseline=median(b);candidate=median(c);gain=100*(1-candidate/baseline);
            noise=Math.max(mad(b,baseline),mad(c,candidate));int w=0;
            for(int i=0;i<b.length;i++)if(c[i]<b[i])w++;
            wins=(double)w/b.length;
            decision=noise>MAX_MAD?"unstable":gain>=MIN_GAIN&&wins>=MIN_WIN?"promising":"not_improved";
        }
        boolean retry(){return decision.equals("unstable")&&gain>=MIN_GAIN&&wins>=MIN_WIN;}
    }
    private TimingPolicy(){}
}
