"""Descriptive timing diagnostics; no timing samples are discarded."""
import statistics

def quantile(values,q):
    x=sorted(values)
    pos=(len(x)-1)*q
    i=int(pos)
    return x[i]+(x[min(i+1,len(x)-1)]-x[i])*(pos-i)

def describe_distribution(values):
    x=sorted(values)
    med=statistics.median(x)
    result={"count":len(x),"min_ns":x[0],"p10_ns":quantile(x,.1),"p90_ns":quantile(x,.9),
            "max_ns":x[-1],"median_ns":med,
            "relative_mad":statistics.median(abs(v-med) for v in x)/med,
            "possible_separated_clusters":None}
    # Heuristic: two sizeable clusters separated by a substantial relative gap.
    # This is not a statistical test for bimodality or a diagnosis of GPU clocks.
    minimum=max(3,(len(x)+4)//5)
    if len(x)>=2*minimum:
        gaps=[(x[i]/x[i-1]-1,i) for i in range(minimum,len(x)-minimum+1)]
        gap,i=max(gaps)
        if gap>=.5:
            low,high=x[:i],x[i:]
            lm,hm=statistics.median(low),statistics.median(high)
            if hm/lm>=1.5:
                result["possible_separated_clusters"]={"low_count":len(low),"high_count":len(high),
                    "low_median_ns":lm,"high_median_ns":hm,"median_ratio":hm/lm,
                    "relative_boundary_gap":gap}
    return result
