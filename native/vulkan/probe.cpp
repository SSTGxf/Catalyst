// Minimal correctness-checked Vulkan compute workload, not a target-app profiler.
#include "timestamps.hpp"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>
#include <cmath>
using catalyst::check;

static std::string quote(const std::string& text) {
    std::ostringstream out;
    out << '"';
    for (unsigned char c : text) {
        if (c=='"' || c=='\\') out << '\\' << char(c);
        else if (c<32) out << "\\u00" << std::hex << std::setw(2) << std::setfill('0') << unsigned(c) << std::dec;
        else out << char(c);
    }
    out << '"';
    return out.str();
}
struct Context {
    VkInstance instance{};
    VkDevice device{};
    VkBuffer buffer{};
    VkDeviceMemory memory{};
    VkDescriptorSetLayout layout{};
    VkDescriptorPool descriptors{};
    VkPipelineLayout pipeline_layout{};
    VkShaderModule shader{};
    VkPipeline pipeline{};
    VkCommandPool commands{};
    VkFence fence{};
    ~Context(){
        if(device){
            vkDeviceWaitIdle(device);
            if(fence) vkDestroyFence(device,fence,nullptr);
            if(commands) vkDestroyCommandPool(device,commands,nullptr);
            if(pipeline) vkDestroyPipeline(device,pipeline,nullptr);
            if(shader) vkDestroyShaderModule(device,shader,nullptr);
            if(pipeline_layout) vkDestroyPipelineLayout(device,pipeline_layout,nullptr);
            if(descriptors) vkDestroyDescriptorPool(device,descriptors,nullptr);
            if(layout) vkDestroyDescriptorSetLayout(device,layout,nullptr);
            if(buffer) vkDestroyBuffer(device,buffer,nullptr);
            if(memory) vkFreeMemory(device,memory,nullptr);
            vkDestroyDevice(device,nullptr);
        }
        if(instance) vkDestroyInstance(instance,nullptr);
    }
};
static std::vector<VkQueueFamilyProperties> queues(VkPhysicalDevice dev) {
    uint32_t n=0; vkGetPhysicalDeviceQueueFamilyProperties(dev,&n,nullptr);
    std::vector<VkQueueFamilyProperties> q(n);
    vkGetPhysicalDeviceQueueFamilyProperties(dev,&n,q.data());
    q.resize(n); return q;
}
static void device_json(std::ostream& out,VkPhysicalDevice dev,uint32_t family,uint32_t bits) {
    VkPhysicalDeviceProperties p{}; vkGetPhysicalDeviceProperties(dev,&p);
    out << "{\"name\":" << quote(p.deviceName) << ",\"vendor_id\":" << p.vendorID
        << ",\"device_id\":" << p.deviceID << ",\"driver_version\":" << p.driverVersion
        << ",\"api_version\":" << p.apiVersion << ",\"device_type\":" << unsigned(p.deviceType)
        << ",\"queue_family\":" << family << ",\"timestamp_valid_bits\":" << bits
        << ",\"timestamp_period_ns\":" << std::setprecision(10) << p.limits.timestampPeriod << "}";
}
int main(int argc,char** argv) {
    try {
        bool list=argc==2 && std::string(argv[1])=="--list";
        if(!list && argc!=5) throw std::runtime_error("Usage: catalyst_vk_probe --list OR shader.spv adapter_index repetitions trace.json");
        Context c;
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion=VK_API_VERSION_1_0;
        auto enumerateVersion=reinterpret_cast<PFN_vkEnumerateInstanceVersion>(vkGetInstanceProcAddr(VK_NULL_HANDLE,"vkEnumerateInstanceVersion"));
        uint32_t loaderVersion=VK_API_VERSION_1_0;
        if(enumerateVersion && enumerateVersion(&loaderVersion)==VK_SUCCESS && loaderVersion>=VK_API_VERSION_1_1)
            app.apiVersion=VK_API_VERSION_1_1;
        VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ici.pApplicationInfo=&app;
        check(vkCreateInstance(&ici,nullptr,&c.instance),"vkCreateInstance");
        uint32_t count=0; check(vkEnumeratePhysicalDevices(c.instance,&count,nullptr),"enumerate devices");
        std::vector<VkPhysicalDevice> devices(count);
        if(count) check(vkEnumeratePhysicalDevices(c.instance,&count,devices.data()),"enumerate devices");
        if(list){
            std::cout << "{\"devices\":[";
            for(uint32_t i=0;i<count;++i){
                if(i) std::cout << ',';
                auto qs=queues(devices[i]);
                VkPhysicalDeviceProperties p{}; vkGetPhysicalDeviceProperties(devices[i],&p);
                std::cout << "{\"index\":" << i << ",\"name\":" << quote(p.deviceName)
                          << ",\"vendor_id\":" << p.vendorID << ",\"device_id\":" << p.deviceID
                          << ",\"driver_version\":" << p.driverVersion << ",\"api_version\":" << p.apiVersion
                          << ",\"device_type\":" << unsigned(p.deviceType);
                VkPhysicalDeviceMemoryProperties memory{}; vkGetPhysicalDeviceMemoryProperties(devices[i],&memory);
                uint64_t localBytes=0;
                for(uint32_t h=0;h<memory.memoryHeapCount;++h)
                    if(memory.memoryHeaps[h].flags&VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) localBytes+=memory.memoryHeaps[h].size;
                std::cout << ",\"limits\":{\"max_workgroup_invocations\":" << p.limits.maxComputeWorkGroupInvocations
                          << ",\"max_workgroup_size_x\":" << p.limits.maxComputeWorkGroupSize[0]
                          << ",\"max_workgroup_count_x\":" << p.limits.maxComputeWorkGroupCount[0]
                          << ",\"max_shared_memory_bytes\":" << p.limits.maxComputeSharedMemorySize
                          << ",\"max_storage_buffer_range\":" << p.limits.maxStorageBufferRange
                          << ",\"device_local_heap_bytes\":" << localBytes << "}";
                auto properties2=reinterpret_cast<PFN_vkGetPhysicalDeviceProperties2>(vkGetInstanceProcAddr(c.instance,"vkGetPhysicalDeviceProperties2"));
                if(properties2 && app.apiVersion>=VK_API_VERSION_1_1 && p.apiVersion>=VK_API_VERSION_1_1){
                    VkPhysicalDeviceSubgroupProperties subgroup{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
                    VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
                    props.pNext=&subgroup;properties2(devices[i],&props);
                    std::cout << ",\"subgroup_size\":" << subgroup.subgroupSize
                              << ",\"subgroup_compute_supported\":" << ((subgroup.supportedStages&VK_SHADER_STAGE_COMPUTE_BIT)?"true":"false");
                }
                std::cout << ",\"queues\":[";
                for(size_t j=0;j<qs.size();++j){
                    if(j) std::cout << ',';
                    std::cout << "{\"index\":" << j << ",\"flags\":" << qs[j].queueFlags
                              << ",\"queue_count\":" << qs[j].queueCount << ",\"timestamp_valid_bits\":" << qs[j].timestampValidBits << "}";
                }
                std::cout << "]}";
            }
            std::cout << "]}\n"; return 0;
        }
        unsigned long index=std::stoul(argv[2]), reps=std::stoul(argv[3]);
        if(index>=count || !reps || reps>1000) throw std::runtime_error("Invalid adapter or repetitions");
        VkPhysicalDevice dev=devices[index];
        auto qs=queues(dev);
        uint32_t family=uint32_t(qs.size());
        for(uint32_t i=0;i<qs.size();++i)
            if(qs[i].queueCount && (qs[i].queueFlags&VK_QUEUE_COMPUTE_BIT) && qs[i].timestampValidBits){family=i;break;}
        if(family==qs.size()) throw std::runtime_error("No compute queue with timestamp support");
        float priority=1.f;
        VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
        VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};di.queueCreateInfoCount=1;di.pQueueCreateInfos=&qi;
        check(vkCreateDevice(dev,&di,nullptr,&c.device),"vkCreateDevice");
        VkQueue queue{};vkGetDeviceQueue(c.device,family,0,&queue);
        constexpr uint32_t elements=65536;
        constexpr uint32_t local=CATALYST_LOCAL_SIZE, items=CATALYST_ITEMS_PER_THREAD;
        static_assert(local>0 && items>0 && elements%(local*items)==0,"Invalid launch geometry");
        constexpr uint32_t groups=elements/(local*items);
        VkPhysicalDeviceProperties limits{};vkGetPhysicalDeviceProperties(dev,&limits);
        if(local>limits.limits.maxComputeWorkGroupSize[0] || local>limits.limits.maxComputeWorkGroupInvocations ||
           groups>limits.limits.maxComputeWorkGroupCount[0]) throw std::runtime_error("Probe workgroup exceeds device limits");
        constexpr VkDeviceSize bytes=elements*sizeof(uint32_t);
        VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};bi.size=bytes;
        bi.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        check(vkCreateBuffer(c.device,&bi,nullptr,&c.buffer),"vkCreateBuffer");
        VkMemoryRequirements req{};vkGetBufferMemoryRequirements(c.device,c.buffer,&req);
        VkPhysicalDeviceMemoryProperties mp{};vkGetPhysicalDeviceMemoryProperties(dev,&mp);
        uint32_t type=mp.memoryTypeCount;
        for(uint32_t i=0;i<mp.memoryTypeCount;++i)
            if((req.memoryTypeBits&(1u<<i)) &&
               (mp.memoryTypes[i].propertyFlags&(VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT))==
               (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)){type=i;break;}
        if(type==mp.memoryTypeCount) throw std::runtime_error("No coherent host-visible memory for probe");
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};ai.allocationSize=req.size;ai.memoryTypeIndex=type;
        check(vkAllocateMemory(c.device,&ai,nullptr,&c.memory),"vkAllocateMemory");
        check(vkBindBufferMemory(c.device,c.buffer,c.memory,0),"vkBindBufferMemory");
        VkDescriptorSetLayoutBinding binding{};binding.binding=0;binding.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        binding.descriptorCount=1;binding.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT;
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};li.bindingCount=1;li.pBindings=&binding;
        check(vkCreateDescriptorSetLayout(c.device,&li,nullptr,&c.layout),"vkCreateDescriptorSetLayout");
        VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1};
        VkDescriptorPoolCreateInfo dpi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};dpi.maxSets=1;dpi.poolSizeCount=1;dpi.pPoolSizes=&ps;
        check(vkCreateDescriptorPool(c.device,&dpi,nullptr,&c.descriptors),"vkCreateDescriptorPool");
        VkDescriptorSetAllocateInfo dsa{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};dsa.descriptorPool=c.descriptors;dsa.descriptorSetCount=1;dsa.pSetLayouts=&c.layout;
        VkDescriptorSet set{};check(vkAllocateDescriptorSets(c.device,&dsa,&set),"vkAllocateDescriptorSets");
        VkDescriptorBufferInfo dbi{c.buffer,0,bytes};
        VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};write.dstSet=set;write.dstBinding=0;write.descriptorCount=1;
        write.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;write.pBufferInfo=&dbi;
        vkUpdateDescriptorSets(c.device,1,&write,0,nullptr);
        VkPipelineLayoutCreateInfo pli{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};pli.setLayoutCount=1;pli.pSetLayouts=&c.layout;
        check(vkCreatePipelineLayout(c.device,&pli,nullptr,&c.pipeline_layout),"vkCreatePipelineLayout");
        std::ifstream spv(argv[1],std::ios::binary|std::ios::ate);
        const auto length=static_cast<std::streamoff>(spv.tellg());
        if(!spv || length<=0 || length>16*1024*1024 || length%4) throw std::runtime_error("Invalid SPIR-V");
        std::vector<uint32_t> code(static_cast<size_t>(length)/4);
        spv.seekg(0);spv.read(reinterpret_cast<char*>(code.data()),static_cast<std::streamsize>(length));
        if(!spv) throw std::runtime_error("Cannot read SPIR-V");
        VkShaderModuleCreateInfo smi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};smi.codeSize=code.size()*4;smi.pCode=code.data();
        check(vkCreateShaderModule(c.device,&smi,nullptr,&c.shader),"vkCreateShaderModule");
        VkComputePipelineCreateInfo pci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        pci.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;pci.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;
        pci.stage.module=c.shader;pci.stage.pName="main";pci.layout=c.pipeline_layout;
        check(vkCreateComputePipelines(c.device,VK_NULL_HANDLE,1,&pci,nullptr,&c.pipeline),"vkCreateComputePipelines");
        VkCommandPoolCreateInfo cpi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};cpi.queueFamilyIndex=family;cpi.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        check(vkCreateCommandPool(c.device,&cpi,nullptr,&c.commands),"vkCreateCommandPool");
        VkCommandBufferAllocateInfo cbai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};cbai.commandPool=c.commands;cbai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;cbai.commandBufferCount=1;
        VkCommandBuffer cmd{};check(vkAllocateCommandBuffers(c.device,&cbai,&cmd),"vkAllocateCommandBuffers");
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};check(vkCreateFence(c.device,&fi,nullptr,&c.fence),"vkCreateFence");
        catalyst::TimestampPair timestamps(c.device,qs[family].timestampValidBits);
        std::ostringstream events;
        for(unsigned long i=0;i<reps;++i){
            void* reset_ptr=nullptr;
            check(vkMapMemory(c.device,c.memory,0,bytes,0,&reset_ptr),"map reset");
            auto* reset_values=static_cast<uint32_t*>(reset_ptr);
            for(uint32_t j=0;j<elements;++j) reset_values[j]=0;
            vkUnmapMemory(c.device,c.memory);
            check(vkResetFences(c.device,1,&c.fence),"reset fence");
            check(vkResetCommandBuffer(cmd,0),"reset command buffer");
            VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            check(vkBeginCommandBuffer(cmd,&begin),"begin command buffer");
            vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,c.pipeline);
            vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,c.pipeline_layout,0,1,&set,0,nullptr);
            VkMemoryBarrier reset_barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            reset_barrier.srcAccessMask=VK_ACCESS_HOST_WRITE_BIT;reset_barrier.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_HOST_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&reset_barrier,0,nullptr,0,nullptr);
            timestamps.begin(cmd);vkCmdDispatch(cmd,groups,1,1);timestamps.end(cmd);
            VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&barrier,0,nullptr,0,nullptr);
            check(vkEndCommandBuffer(cmd),"end command buffer");
            VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};submit.commandBufferCount=1;submit.pCommandBuffers=&cmd;
            auto start=std::chrono::steady_clock::now();
            check(vkQueueSubmit(queue,1,&submit,c.fence),"queue submit");
            check(vkWaitForFences(c.device,1,&c.fence,VK_TRUE,UINT64_MAX),"wait fence");
            auto bound=std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count();
            auto r=timestamps.read_after_completion();
            if(!r.available) throw std::runtime_error("Unavailable GPU timestamp");
            void* ptr=nullptr;check(vkMapMemory(c.device,c.memory,0,bytes,0,&ptr),"map output");
            auto* values=static_cast<const uint32_t*>(ptr);
            bool correct=true;
            for(uint32_t j=0;j<elements;++j) if(values[j]!=j*3u+7u){correct=false;break;}
            vkUnmapMemory(c.device,c.memory);
            if(!correct) throw std::runtime_error("Compute result mismatch");
            if(i) events << ',';
            events << "{\"sequence\":" << i << ",\"name\":\"probe_compute\",\"groups\":[" << groups
                   << ",1,1],\"work_items\":" << elements << ",\"start_tick\":" << r.start << ",\"end_tick\":" << r.end
                   << ",\"available\":true,\"interval_upper_bound_ns\":" << std::setprecision(17) << bound << "}";
        }
        std::ofstream output(argv[4],std::ios::binary);
        output << "{\"schema\":\"catalyst.vulkan.dispatch.v1\",\"device\":";
        device_json(output,dev,family,qs[family].timestampValidBits);
        output << ",\"dispatches\":[" << events.str() << "]}\n";
        output.close();if(!output) throw std::runtime_error("Cannot write trace");
        return 0;
    } catch(const std::exception& e){std::cerr << e.what() << '\n';return 1;}
}
