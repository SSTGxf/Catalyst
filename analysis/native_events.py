"""Classify compiler-resolved API calls and allocation expressions as engineering evidence.

API names alone never prove receiver type, object identity, ordering or lifetime.
"""
import re

# Match exact identifiers; ambiguous names require the known API receiver type.
FREE_FUNCTIONS={
    "malloc":"allocate","calloc":"allocate","realloc":"reallocate","aligned_alloc":"allocate","free":"release",
    "vkAllocateMemory":"allocate","vkFreeMemory":"release","vkCreateBuffer":"create_resource","vkDestroyBuffer":"release_resource",
    "vkCreateImage":"create_resource","vkDestroyImage":"release_resource","vkBindBufferMemory":"bind_resource",
    "vkMapMemory":"map","vkUnmapMemory":"unmap","vkQueueSubmit":"submit","vkQueueSubmit2":"submit",
    "vkWaitForFences":"wait","vkResetFences":"reset_sync","vkSignalSemaphore":"signal",
    "vkWaitSemaphores":"wait","vkCmdPipelineBarrier":"barrier","vkCmdPipelineBarrier2":"barrier",
    "vkCmdDispatch":"dispatch","vkCmdCopyBuffer":"transfer","vkQueuePresentKHR":"present",
    "cudaMalloc":"allocate","cudaFree":"release","cudaMemcpy":"transfer","cudaMemcpyAsync":"transfer",
    "cudaDeviceSynchronize":"wait","cudaStreamSynchronize":"wait","cudaEventRecord":"signal",
    "clCreateBuffer":"create_resource","clReleaseMemObject":"release_resource","clEnqueueNDRangeKernel":"dispatch",
    "clWaitForEvents":"wait","clFinish":"wait","clEnqueueReadBuffer":"transfer","clEnqueueWriteBuffer":"transfer",
    "WaitForSingleObject":"wait","WaitForMultipleObjects":"wait","SetEvent":"signal","ResetEvent":"reset_sync",
    "EnterCriticalSection":"lock","LeaveCriticalSection":"unlock","pthread_mutex_lock":"lock","pthread_mutex_unlock":"unlock"}
MEMBER_GROUPS=(
    (r'\bID3D11Device\d*\b|\bID3D12Device\d*\b',{"CreateBuffer":"create_resource","CreateTexture2D":"create_resource","CreateCommittedResource":"create_resource","CreatePlacedResource":"create_resource","CreateFence":"create_sync"}),
    (r'\bID3D11DeviceContext\d*\b|\bID3D12GraphicsCommandList\d*\b',{"Map":"map","Unmap":"unmap","CopyResource":"transfer","CopyBufferRegion":"transfer","CopySubresourceRegion":"transfer","Dispatch":"dispatch","ResourceBarrier":"barrier","Flush":"submit","End":"signal","GetData":"wait_query"}),
    (r'\bID3D12CommandQueue\b',{"Signal":"signal","Wait":"wait","ExecuteCommandLists":"submit"}),
    (r'\bID3D12Fence\d*\b',{"Signal":"signal","SetEventOnCompletion":"wait_registration","GetCompletedValue":"query_sync"}),
    (r'\bIDXGISwapChain\d*\b',{"Present":"present","Present1":"present"}),
    (r'\bstd::(?:recursive_|timed_|shared_)?mutex\b',{"lock":"lock","unlock":"unlock","try_lock":"try_lock","lock_shared":"lock","unlock_shared":"unlock"}),
    (r'\bstd::condition_variable(?:_any)?\b',{"wait":"wait","wait_for":"wait","wait_until":"wait","notify_one":"signal","notify_all":"signal"}),
    (r'\bstd::(?:vector|basic_string)\s*<',{"reserve":"reserve","resize":"resize","push_back":"append","emplace_back":"append","clear":"clear"}))

def walk(node):
    stack=[node]
    while stack:
        n=stack.pop()
        if not isinstance(n,dict): continue
        yield n;stack.extend(reversed(n.get("inner",[])))

def refs(node):
    result={}
    for n in walk(node):
        if n.get("kind")=="DeclRefExpr":
            r=n.get("referencedDecl",{})
            if r.get("kind") in ("VarDecl","ParmVarDecl","FieldDecl") and isinstance(r.get("id"),str):
                result[r["id"]]={"id":r["id"],"name":r.get("name"),"type":r.get("type",{}).get("qualType")}
        elif n.get("kind")=="MemberExpr" and n.get("referencedMemberDecl") and not n.get("type",{}).get("qualType")=="<bound member function type>":
            key=n["referencedMemberDecl"];result[key]={"id":key,"name":n.get("name"),"type":n.get("type",{}).get("qualType")}
    return list(result.values())[:32]

def classify(node):
    kind=node.get("kind")
    if kind in ("CXXNewExpr","CXXDeleteExpr"):
        return {"category":"allocate" if kind=="CXXNewExpr" else "release","api":kind,"references":refs(node),"evidence":"compiler_expression"}
    if kind not in ("CallExpr","CXXMemberCallExpr","CXXOperatorCallExpr"): return None
    children=node.get("inner",[])
    if not children: return None
    callee=children[0]
    # Walk only transparent callee wrappers; do not infer nested calls or
    # callbacks as the target of the outer call.
    while callee.get("kind") in ("ImplicitCastExpr","ParenExpr") and len(callee.get("inner",[]))==1:
        callee=callee["inner"][0]
    category=None;name=None;receiver=None
    if callee.get("kind")=="DeclRefExpr":
        ref=callee.get("referencedDecl",{})
        if ref.get("kind")=="FunctionDecl" and ref.get("id"):
            name=ref.get("name");category=FREE_FUNCTIONS.get(name)
    elif callee.get("kind")=="MemberExpr" and callee.get("referencedMemberDecl"):
        name=callee.get("name")
        receivers=callee.get("inner",[])
        if receivers:
            receiver=receivers[0].get("type",{}).get("qualType","")
            for pattern,names in MEMBER_GROUPS:
                if re.search(pattern,receiver) and name in names: category=names[name];break
    if not category: return None
    return {"category":category,"api":name,"receiver_type":receiver,"references":refs(node),
            "evidence":"compiler_declaration_candidate"}

def summarize(events):
    categories={}
    for event in events:
        key=event["category"];categories[key]=categories.get(key,0)+1
    return {"counts":categories,"limitations":["Exact compiler-resolved call names and receiver types are candidates; same-name free functions may be unrelated.",
             "References include arguments and receivers, not proven resource handles or alias identities.",
             "No assertion that allocation is paired, wait is redundant, or a resource is safe to reuse."]}
