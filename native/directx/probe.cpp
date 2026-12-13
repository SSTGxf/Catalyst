// Read-only DXGI adapter enumeration and actual feature-level device creation.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dxgi1_2.h>
#include <d3d11.h>
#include <d3d12.h>
#include <wrl/client.h>
#include <iostream>
#include <sstream>
#include <iomanip>
#include <string>
using Microsoft::WRL::ComPtr;

static std::string utf8(const wchar_t* s){
    int n=WideCharToMultiByte(CP_UTF8,0,s,-1,nullptr,0,nullptr,nullptr);
    if(n<=0)return "";
    std::string out(size_t(n),'\0');
    WideCharToMultiByte(CP_UTF8,0,s,-1,out.data(),n,nullptr,nullptr);
    out.pop_back();return out;
}
static std::string quote(const std::string& s){
    std::ostringstream out;out<<'"';
    for(unsigned char c:s){
        if(c=='"'||c=='\\')out<<'\\'<<char(c);
        else if(c<32)out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(c)<<std::dec;
        else out<<char(c);
    }
    out<<'"';return out.str();
}
static std::string luid(LUID id){
    std::ostringstream out;
    out<<"luid_0x"<<std::hex<<std::setw(8)<<std::setfill('0')<<static_cast<unsigned long>(id.HighPart)
       <<"_0x"<<std::setw(8)<<static_cast<unsigned long>(id.LowPart);
    return out.str();
}
int main(){
    ComPtr<IDXGIFactory1> factory;
    if(FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))))return 1;
    HMODULE lib=LoadLibraryW(L"d3d12.dll");
    using Create12=HRESULT(WINAPI*)(IUnknown*,D3D_FEATURE_LEVEL,REFIID,void**);
    auto create12=lib?reinterpret_cast<Create12>(GetProcAddress(lib,"D3D12CreateDevice")):nullptr;
    std::cout<<"{\"backend\":\"dxgi\",\"devices\":[";
    bool first=true;
    for(UINT i=0;;++i){
        ComPtr<IDXGIAdapter1> a;
        HRESULT hr=factory->EnumAdapters1(i,&a);
        if(hr==DXGI_ERROR_NOT_FOUND)break;
        if(FAILED(hr)){if(lib)FreeLibrary(lib);return 1;}
        DXGI_ADAPTER_DESC1 d{};
        if(FAILED(a->GetDesc1(&d)))continue;
        D3D_FEATURE_LEVEL f11{};
        D3D_FEATURE_LEVEL levels[]={D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0,D3D_FEATURE_LEVEL_10_1,
                                    D3D_FEATURE_LEVEL_10_0,D3D_FEATURE_LEVEL_9_3,D3D_FEATURE_LEVEL_9_2,D3D_FEATURE_LEVEL_9_1};
        ComPtr<ID3D11Device> dev11;
        hr=D3D11CreateDevice(a.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,levels,7,D3D11_SDK_VERSION,&dev11,&f11,nullptr);
        if(hr==E_INVALIDARG)
            hr=D3D11CreateDevice(a.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,levels+1,6,D3D11_SDK_VERSION,&dev11,&f11,nullptr);
        bool dx11=SUCCEEDED(hr);
        unsigned f12=0;
        if(create12){
            D3D_FEATURE_LEVEL choices[]={D3D_FEATURE_LEVEL_12_2,D3D_FEATURE_LEVEL_12_1,D3D_FEATURE_LEVEL_12_0,
                                        D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0};
            for(auto level:choices){
                ComPtr<ID3D12Device> dev12;
                if(SUCCEEDED(create12(a.Get(),level,IID_PPV_ARGS(&dev12)))){f12=unsigned(level);break;}
            }
        }
        if(!first)std::cout<<',';
        first=false;
        std::cout<<"{\"index\":"<<i<<",\"name\":"<<quote(utf8(d.Description))
                 <<",\"vendor_id\":"<<d.VendorId<<",\"device_id\":"<<d.DeviceId
                 <<",\"luid\":"<<quote(luid(d.AdapterLuid))
                 <<",\"software\":"<<((d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)?"true":"false")
                 <<",\"dedicated_video_bytes\":"<<d.DedicatedVideoMemory
                 <<",\"shared_system_bytes\":"<<d.SharedSystemMemory
                 <<",\"d3d11_feature_level\":"<< (dx11?unsigned(f11):0)
                 <<",\"d3d12_feature_level\":"<<f12<<"}";
    }
    std::cout<<"]}\n";
    if(lib)FreeLibrary(lib);
    return 0;
}
