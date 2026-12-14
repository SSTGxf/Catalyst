package com.catalyst.mobile;
import org.junit.Test;
import static org.junit.Assert.*;
public class TimingPolicyTest {
    @Test public void stableWin(){
        TimingPolicy.Result r=new TimingPolicy.Result(new double[]{10,10,10,10,10},new double[]{8,8,8,8,8});
        assertEquals("promising",r.decision);assertEquals(20,r.gain,1e-8);assertFalse(r.retry());
    }
    @Test public void noise(){
        TimingPolicy.Result r=new TimingPolicy.Result(new double[]{10,10,10,10,10},new double[]{6,7,8,9,9.5});
        assertEquals("unstable",r.decision);assertTrue(r.retry());
    }
    @Test public void stableMiss(){
        TimingPolicy.Result r=new TimingPolicy.Result(new double[]{10,10,10,10,10},new double[]{10,10,10,10,10});
        assertEquals("not_improved",r.decision);assertFalse(r.retry());
    }
    @Test(expected=IllegalArgumentException.class) public void invalid(){
        new TimingPolicy.Result(new double[]{10,10,10,10,10},new double[]{8,8,8,8,Double.NaN});
    }
}
