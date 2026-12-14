#include <jni.h>
#include <vulkan/vulkan.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

static void check(VkResult r,const char* op) {
    if(r!=VK_SUCCESS) throw std::runtime_error(std::string(op)+" failed ("+std::to_string(r)+")");
}
static std::string jsonstr(const char* p) {
    std::string s="\""; for(;*p;++p){unsigned char c=*p;if(c=='"'||c=='\\')s+='\\';if(c>=32)s+=char(c);} return s+"\"";
}
struct Context {
    VkInstance inst{}; VkPhysicalDevice phys{}; VkDevice dev{}; VkQueue queue{};
    uint32_t family{},bits{}; VkPhysicalDeviceProperties props{}; VkPhysicalDeviceMemoryProperties mem{};
    VkCommandPool pool{}; VkDescriptorSetLayout dsl{}; VkPipelineLayout layout{};
    VkDescriptorPool dp{}; VkQueryPool qp{}; VkFence fence{}; VkCommandBuffer cmd{};
    Context()=default; Context(const Context&)=delete;
    ~Context(){
        if(dev){vkDeviceWaitIdle(dev);if(fence)vkDestroyFence(dev,fence,nullptr);if(qp)vkDestroyQueryPool(dev,qp,nullptr);
        if(dp)vkDestroyDescriptorPool(dev,dp,nullptr);if(layout)vkDestroyPipelineLayout(dev,layout,nullptr);
        if(dsl)vkDestroyDescriptorSetLayout(dev,dsl,nullptr);if(pool)vkDestroyCommandPool(dev,pool,nullptr);vkDestroyDevice(dev,nullptr);}
        if(inst)vkDestroyInstance(inst,nullptr);
    }
    void init(bool requireTiming){
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};app.pApplicationName="Catalyst Mobile";app.apiVersion=VK_API_VERSION_1_0;
        VkInstanceCreateInfo ic{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};ic.pApplicationInfo=&app;
        check(vkCreateInstance(&ic,nullptr,&inst),"vkCreateInstance");
        uint32_t count=0;check(vkEnumeratePhysicalDevices(inst,&count,nullptr),"enumerate devices");
        if(!count)throw std::runtime_error("No Vulkan physical device");
        std::vector<VkPhysicalDevice> list(count);check(vkEnumeratePhysicalDevices(inst,&count,list.data()),"enumerate devices");
        int score=-1;
        for(auto p:list){
            VkPhysicalDeviceProperties pr{};vkGetPhysicalDeviceProperties(p,&pr);
            uint32_t n=0;vkGetPhysicalDeviceQueueFamilyProperties(p,&n,nullptr);std::vector<VkQueueFamilyProperties> q(n);
            vkGetPhysicalDeviceQueueFamilyProperties(p,&n,q.data());
            for(uint32_t i=0;i<n;++i)if(q[i].queueCount&&(q[i].queueFlags&VK_QUEUE_COMPUTE_BIT)&&(!requireTiming||q[i].timestampValidBits)){
                int rank=(pr.deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU||pr.deviceType==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU?10:0)+(q[i].timestampValidBits?2:0);
                if(rank>score){score=rank;phys=p;props=pr;family=i;bits=q[i].timestampValidBits;}
            }
        }
        if(!phys)throw std::runtime_error("No Vulkan compute queue with required timestamps");
        if(!requireTiming)return;
        if(props.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU)throw std::runtime_error("Software Vulkan device is not eligible for GPU timing");
        if(!(props.limits.timestampPeriod>0)||props.limits.maxComputeWorkGroupInvocations<64||
           props.limits.maxComputeWorkGroupSize[0]<8||props.limits.maxComputeWorkGroupSize[1]<8||
           props.limits.maxComputeSharedMemorySize<32*20*4+16*36*4)
            throw std::runtime_error("Device limits cannot run all GEMM variants");
        vkGetPhysicalDeviceMemoryProperties(phys,&mem);
        float priority=1;VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
        VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};di.queueCreateInfoCount=1;di.pQueueCreateInfos=&qi;
        check(vkCreateDevice(phys,&di,nullptr,&dev),"vkCreateDevice");vkGetDeviceQueue(dev,family,0,&queue);
        VkCommandPoolCreateInfo pc{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};pc.queueFamilyIndex=family;pc.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        check(vkCreateCommandPool(dev,&pc,nullptr,&pool),"command pool");
        VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};ca.commandPool=pool;ca.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ca.commandBufferCount=1;
        check(vkAllocateCommandBuffers(dev,&ca,&cmd),"command buffer");
        VkDescriptorSetLayoutBinding bindings[4]{};
        for(uint32_t i=0;i<4;++i){bindings[i].binding=i;bindings[i].descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;bindings[i].descriptorCount=1;bindings[i].stageFlags=VK_SHADER_STAGE_COMPUTE_BIT;}
        VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};dl.bindingCount=4;dl.pBindings=bindings;
        check(vkCreateDescriptorSetLayout(dev,&dl,nullptr,&dsl),"descriptor layout");
        VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT,0,16};VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pl.setLayoutCount=1;pl.pSetLayouts=&dsl;pl.pushConstantRangeCount=1;pl.pPushConstantRanges=&range;
        check(vkCreatePipelineLayout(dev,&pl,nullptr,&layout),"pipeline layout");
        VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,4};VkDescriptorPoolCreateInfo pd{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};pd.maxSets=1;pd.poolSizeCount=1;pd.pPoolSizes=&size;
        check(vkCreateDescriptorPool(dev,&pd,nullptr,&dp),"descriptor pool");
        VkQueryPoolCreateInfo qpi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};qpi.queryType=VK_QUERY_TYPE_TIMESTAMP;qpi.queryCount=2;
        check(vkCreateQueryPool(dev,&qpi,nullptr,&qp),"timestamp pool");
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};check(vkCreateFence(dev,&fi,nullptr,&fence),"fence");
    }
    std::string identity() const {
        std::ostringstream o;o<<"{\"name\":"<<jsonstr(props.deviceName)<<",\"vendor_id\":"<<props.vendorID<<",\"device_id\":"<<props.deviceID
        <<",\"driver_version\":"<<props.driverVersion<<",\"api_version\":"<<props.apiVersion<<",\"queue_family\":"<<family
        <<",\"timestamp_bits\":"<<bits<<",\"timestamp_period_ns\":"<<props.limits.timestampPeriod
        <<",\"max_shared_bytes\":"<<props.limits.maxComputeSharedMemorySize<<",\"device_type\":"<<props.deviceType<<"}";return o.str();
    }
};
struct Buffer {
    Context& c;VkBuffer buf{};VkDeviceMemory memory{};float* ptr{};VkDeviceSize bytes{};
    explicit Buffer(Context& ctx):c(ctx){} Buffer(const Buffer&)=delete;
    ~Buffer(){if(ptr)vkUnmapMemory(c.dev,memory);if(buf)vkDestroyBuffer(c.dev,buf,nullptr);if(memory)vkFreeMemory(c.dev,memory,nullptr);}
    void init(size_t count){
        bytes=count*sizeof(float);VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};bi.size=bytes;bi.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        check(vkCreateBuffer(c.dev,&bi,nullptr,&buf),"buffer");
        VkMemoryRequirements mr{};vkGetBufferMemoryRequirements(c.dev,buf,&mr);
        uint32_t type=UINT32_MAX;for(uint32_t i=0;i<c.mem.memoryTypeCount;++i)if((mr.memoryTypeBits&(1u<<i))&&
           (c.mem.memoryTypes[i].propertyFlags&(VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT))==(VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)){type=i;break;}
        if(type==UINT32_MAX)throw std::runtime_error("No coherent host-visible storage memory");
        VkMemoryAllocateInfo ma{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};ma.allocationSize=mr.size;ma.memoryTypeIndex=type;
        check(vkAllocateMemory(c.dev,&ma,nullptr,&memory),"allocate buffer memory");check(vkBindBufferMemory(c.dev,buf,memory,0),"bind buffer");
        void* mapped=nullptr;check(vkMapMemory(c.dev,memory,0,VK_WHOLE_SIZE,0,&mapped),"map buffer");ptr=static_cast<float*>(mapped);
    }
};
struct Pipeline {
    Context& c;VkPipeline pipeline{};VkShaderModule module{};
    explicit Pipeline(Context& ctx):c(ctx){} Pipeline(const Pipeline&)=delete;
    ~Pipeline(){if(pipeline)vkDestroyPipeline(c.dev,pipeline,nullptr);if(module)vkDestroyShaderModule(c.dev,module,nullptr);}
    void init(const std::vector<uint32_t>& words){
        VkShaderModuleCreateInfo sm{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};sm.codeSize=words.size()*4;sm.pCode=words.data();
        check(vkCreateShaderModule(c.dev,&sm,nullptr,&module),"shader module");
        VkComputePipelineCreateInfo pi{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};pi.layout=c.layout;
        pi.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;pi.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;pi.stage.module=module;pi.stage.pName="main";
        check(vkCreateComputePipelines(c.dev,VK_NULL_HANDLE,1,&pi,nullptr,&pipeline),"compute pipeline");
    }
};
struct Params {uint32_t m,n,k,flags;};
struct Workload {
    Context& c;Buffer a,b,out,bias;VkDescriptorSet set{};Params p{};std::vector<float> ref;
    explicit Workload(Context& ctx):c(ctx),a(ctx),b(ctx),out(ctx),bias(ctx){}
    void init(uint32_t m,uint32_t n,uint32_t k){
        p={m,n,k,0};a.init(size_t(m)*k);b.init(size_t(k)*n);out.init(size_t(m)*n);bias.init(n);
        for(size_t i=0;i<size_t(m)*k;++i)a.ptr[i]=float(int((i*13+7)%31)-15)/16.0f;
        for(size_t i=0;i<size_t(k)*n;++i)b.ptr[i]=float(int((i*17+3)%29)-14)/16.0f;
        std::fill(bias.ptr,bias.ptr+n,0.0f);ref.resize(size_t(m)*n);
        for(uint32_t r=0;r<m;++r)for(uint32_t col=0;col<n;++col){float v=0;for(uint32_t j=0;j<k;++j)v+=a.ptr[size_t(r)*k+j]*b.ptr[size_t(j)*n+col];ref[size_t(r)*n+col]=v;}
        check(vkResetDescriptorPool(c.dev,c.dp,0),"reset descriptors");
        VkDescriptorSetAllocateInfo da{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};da.descriptorPool=c.dp;da.descriptorSetCount=1;da.pSetLayouts=&c.dsl;
        check(vkAllocateDescriptorSets(c.dev,&da,&set),"descriptor set");
        Buffer* buffers[4]={&a,&b,&out,&bias};VkDescriptorBufferInfo info[4]{};VkWriteDescriptorSet writes[4]{};
        for(uint32_t i=0;i<4;++i){info[i]={buffers[i]->buf,0,buffers[i]->bytes};writes[i].sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;writes[i].dstSet=set;writes[i].dstBinding=i;writes[i].descriptorCount=1;writes[i].descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;writes[i].pBufferInfo=&info[i];}
        vkUpdateDescriptorSets(c.dev,4,writes,0,nullptr);
    }
    double run(Pipeline& pipeline){
        std::fill(out.ptr,out.ptr+ref.size(),std::numeric_limits<float>::quiet_NaN());
        check(vkResetCommandBuffer(c.cmd,0),"reset command");VkCommandBufferBeginInfo cb{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};cb.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        check(vkBeginCommandBuffer(c.cmd,&cb),"begin command");
        vkCmdResetQueryPool(c.cmd,c.qp,0,2);
        VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER};host.srcAccessMask=VK_ACCESS_HOST_WRITE_BIT;host.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
        vkCmdPipelineBarrier(c.cmd,VK_PIPELINE_STAGE_HOST_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&host,0,nullptr,0,nullptr);
        vkCmdBindPipeline(c.cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline.pipeline);vkCmdBindDescriptorSets(c.cmd,VK_PIPELINE_BIND_POINT_COMPUTE,c.layout,0,1,&set,0,nullptr);
        vkCmdPushConstants(c.cmd,c.layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(p),&p);
        vkCmdWriteTimestamp(c.cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,c.qp,0);
        vkCmdDispatch(c.cmd,(p.n+31)/32,(p.m+31)/32,1);
        vkCmdWriteTimestamp(c.cmd,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,c.qp,1);
        VkMemoryBarrier read{VK_STRUCTURE_TYPE_MEMORY_BARRIER};read.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;read.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(c.cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&read,0,nullptr,0,nullptr);
        check(vkEndCommandBuffer(c.cmd),"end command");check(vkResetFences(c.dev,1,&c.fence),"reset fence");
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};si.commandBufferCount=1;si.pCommandBuffers=&c.cmd;
        check(vkQueueSubmit(c.queue,1,&si,c.fence),"submit");
        VkResult waited=vkWaitForFences(c.dev,1,&c.fence,VK_TRUE,10000000000ULL);
        // Do not destroy submitted buffers/pipelines while the queue is using them.
        if(waited!=VK_SUCCESS){vkDeviceWaitIdle(c.dev);check(waited,"wait GPU");}
        for(size_t i=0;i<ref.size();++i)if(!std::isfinite(out.ptr[i])||std::abs(out.ptr[i]-ref[i])>0.002f+0.0002f*std::abs(ref[i]))throw std::runtime_error("GEMM numerical validation failed");
        uint64_t ticks[2]{};check(vkGetQueryPoolResults(c.dev,c.qp,0,2,sizeof(ticks),ticks,sizeof(uint64_t),VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT),"read GPU timestamp");
        uint64_t delta=ticks[1]-ticks[0];if(c.bits<64)delta&=(uint64_t(1)<<c.bits)-1;
        double ns=double(delta)*c.props.limits.timestampPeriod;if(!std::isfinite(ns)||ns<=0)throw std::runtime_error("Invalid GPU timestamp interval");return ns;
    }
};
static std::vector<uint32_t> words(JNIEnv* e,jbyteArray a){
    if(!a)throw std::runtime_error("Missing shader");jsize n=e->GetArrayLength(a);if(n<20||n>1024*1024||n%4)throw std::runtime_error("Invalid shader size");
    std::vector<uint32_t> result(size_t(n)/4);e->GetByteArrayRegion(a,0,n,reinterpret_cast<jbyte*>(result.data()));
    if(result[0]!=0x07230203u)throw std::runtime_error("Invalid SPIR-V magic");return result;
}
static jstring error(JNIEnv* e,const std::exception& ex){std::string s="{\"error\":"+jsonstr(ex.what())+"}";return e->NewStringUTF(s.c_str());}
extern "C" JNIEXPORT jstring JNICALL Java_com_catalyst_mobile_NativeBridge_gpuInfo(JNIEnv* e,jclass){
    try{Context c;c.init(false);return e->NewStringUTF(c.identity().c_str());}catch(const std::exception& ex){return error(e,ex);}
}
extern "C" JNIEXPORT jstring JNICALL Java_com_catalyst_mobile_NativeBridge_trial(JNIEnv* e,jclass,jbyteArray baseline,jbyteArray candidate,jint count){
    try{
        if(count<5||count>31)throw std::runtime_error("Invalid sample count");
        Context c;c.init(true);Pipeline pb(c),pc(c);pb.init(words(e,baseline));pc.init(words(e,candidate));
        for(auto shape:std::vector<Params>{{1,1,1,0},{33,65,31,0},{64,96,64,0}}){Workload w(c);w.init(shape.m,shape.n,shape.k);w.run(pb);w.run(pc);}
        std::vector<double> b,v;{Workload w(c);w.init(256,256,256);
            for(int i=0;i<count+2;++i){double x,y;if(i%2){y=w.run(pc);x=w.run(pb);}else{x=w.run(pb);y=w.run(pc);}if(i>=2){b.push_back(x);v.push_back(y);}}
        }
        std::ostringstream o;o.precision(12);o<<"{\"device\":"<<c.identity()<<",\"shape\":[256,256,256],\"precision\":\"fp32\",\"correctness\":true,\"baseline_ns\":[";
        for(size_t i=0;i<b.size();++i){if(i)o<<',';o<<b[i];}o<<"],\"candidate_ns\":[";
        for(size_t i=0;i<v.size();++i){if(i)o<<',';o<<v[i];}o<<"]}";return e->NewStringUTF(o.str().c_str());
    }catch(const std::exception& ex){return error(e,ex);}
}
extern "C" JNIEXPORT jstring JNICALL Java_com_catalyst_mobile_NativeBridge_cpu(JNIEnv* e,jclass){
    using Clock=std::chrono::steady_clock;std::ostringstream o;o<<"{\"unit\":\"ms\",\"samples\":[";
    uint64_t checksum=0;for(int run=0;run<7;++run){volatile uint64_t x=uint64_t(run+1);auto start=Clock::now();
        for(uint32_t j=0;j<4000000;++j)x=x*6364136223846793005ULL+1442695040888963407ULL;
        double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();checksum^=x;if(run>=2){if(run>2)o<<',';o<<ms;}}
    o<<"],\"checksum\":\""<<checksum<<"\"}";return e->NewStringUTF(o.str().c_str());
}
