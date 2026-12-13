#pragma once
#include <vulkan/vulkan.h>
#include <cstdint>
#include <stdexcept>

namespace catalyst {
inline void check(VkResult result, const char* operation) {
    if (result != VK_SUCCESS) throw std::runtime_error(operation);
}

// Caller owns queue/command-buffer synchronization. Never reuse query slots
// until the associated submission completes. One pair per measured interval.
class TimestampPair {
    VkDevice device_;
    VkQueryPool pool_ = VK_NULL_HANDLE;
public:
    explicit TimestampPair(VkDevice device, uint32_t valid_bits) : device_(device) {
        if (!valid_bits || valid_bits > 64) throw std::runtime_error("Queue lacks timestamps");
        VkQueryPoolCreateInfo info{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        info.queryType=VK_QUERY_TYPE_TIMESTAMP;
        info.queryCount=2;
        check(vkCreateQueryPool(device_,&info,nullptr,&pool_),"vkCreateQueryPool");
    }
    TimestampPair(const TimestampPair&)=delete;
    TimestampPair& operator=(const TimestampPair&)=delete;
    ~TimestampPair(){ vkDestroyQueryPool(device_,pool_,nullptr); }
    void begin(VkCommandBuffer cmd) {
        vkCmdResetQueryPool(cmd,pool_,0,2);
        vkCmdWriteTimestamp(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,pool_,0);
    }
    void end(VkCommandBuffer cmd) {
        vkCmdWriteTimestamp(cmd,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,pool_,1);
    }
    struct Result { uint64_t start, end; bool available; };
    Result read_after_completion() const {
        uint64_t data[4]={};
        VkResult r=vkGetQueryPoolResults(device_,pool_,0,2,sizeof(data),data,
                            2*sizeof(uint64_t),VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WITH_AVAILABILITY_BIT);
        if (r!=VK_SUCCESS && r!=VK_NOT_READY) check(r,"vkGetQueryPoolResults");
        return {data[0],data[2],r==VK_SUCCESS && data[1]!=0 && data[3]!=0};
    }
};
}
