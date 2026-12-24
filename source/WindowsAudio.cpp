// Endpoint-only stereo PCM adapter. Never requests eCapture or changes the default device.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace audio {
constexpr int rate = 48000;
constexpr int block = 240;
constexpr int channels = 2;
using Frame = std::array<std::int16_t, 2>;

std::int16_t sample(float value) {
    if (!std::isfinite(value)) return 0;
    return static_cast<std::int16_t>(std::lrint(std::clamp(value, -1.0f, 1.0f) *
                                                (value < 0 ? 32768.0f : 32767.0f)));
}

// Interpolate across packet boundaries. Never join samples across a device discontinuity.
class Converter {
    unsigned inputRate;
    std::uint64_t step = 0;
    bool have = false;
    std::array<float,2> last{};
public:
    explicit Converter(unsigned hz) : inputRate(hz) {}
    void reset() { have = false; step = 0; }
    void accept(float l, float r, std::vector<Frame>& result) {
        if (!have) {
            last = {l,r};
            have = true;
            return;
        }
        while (step < rate) {
            float t = static_cast<float>(step) / rate;
            result.push_back({sample(last[0] + t * (l-last[0])),
                              sample(last[1] + t * (r-last[1]))});
            step += inputRate;
        }
        step -= rate;
        last = {l,r};
    }
};

int check() {
    if (block*200!=rate || sizeof(Frame)!=channels*2 || sample(-1)!=-32768 || sample(1)!=32767 ||
        sample(std::nanf(""))!=0 || sample(0)!=0) return 1;
    for (unsigned input : {44100u,48000u,96000u}) {
        Converter converter(input);
        std::vector<Frame> data;
        for (unsigned i=0;i<=input;++i)
            converter.accept(.25f,-.5f,data);
        if (data.size()!=rate || data.front()[0]!=8192 || data.back()[1]!=-16384) return 2;
        converter.reset();
        converter.accept(0,0,data);
        if (data.size()!=rate) return 3;
    }
    return 0;
}
}

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <ks.h>
#include <ksmedia.h>
#include <mmreg.h>

namespace {
using namespace audio;

template<typename T>
struct Com {
    T* value=nullptr;
    ~Com(){if (value) value->Release();}
    T* operator->() const {return value;}
    void** out(){return reinterpret_cast<void**>(&value);}
};

bool transfer(HANDLE pipe, void* data, size_t size, bool send) {
    auto* p = static_cast<BYTE*>(data);
    while (size) {
        DWORD count=0;
        DWORD n=static_cast<DWORD>(std::min<size_t>(size,65536));
        BOOL ok=send ? WriteFile(pipe,p,n,&count,nullptr) : ReadFile(pipe,p,n,&count,nullptr);
        if (!ok || !count) return false;
        size -= count; p += count;
    }
    return true;
}

// The endpoint drives the loop, independent of the system timer granularity.
// WASAPI supports loopback event notification on Windows 10 1703 and newer.
struct AudioEvent {
    HANDLE value=CreateEventW(nullptr,FALSE,FALSE,nullptr);
    ~AudioEvent(){if (value) CloseHandle(value);}
    bool attach(IAudioClient* client) {
        return value && SUCCEEDED(client->SetEventHandle(value));
    }
};

int capture(IAudioClient* client,AudioEvent& event) {
    WAVEFORMATEX* mix=nullptr;
    if (FAILED(client->GetMixFormat(&mix))) return 10;
    struct Cleanup { WAVEFORMATEX* p; ~Cleanup(){CoTaskMemFree(p);} } cleanup{mix};
    unsigned tag=mix->wFormatTag;
    if (tag==WAVE_FORMAT_EXTENSIBLE && mix->cbSize>=22) {
        auto* f=reinterpret_cast<WAVEFORMATEXTENSIBLE*>(mix);
        if (IsEqualGUID(f->SubFormat,KSDATAFORMAT_SUBTYPE_IEEE_FLOAT)) tag=WAVE_FORMAT_IEEE_FLOAT;
        else if (IsEqualGUID(f->SubFormat,KSDATAFORMAT_SUBTYPE_PCM)) tag=WAVE_FORMAT_PCM;
    }
    const bool fp=(tag==WAVE_FORMAT_IEEE_FLOAT && mix->wBitsPerSample==32);
    const bool pcm=(tag==WAVE_FORMAT_PCM && mix->wBitsPerSample==16);
    if ((!fp && !pcm) || mix->nChannels<1 || mix->nChannels>2 ||
        mix->nSamplesPerSec<16000 || mix->nSamplesPerSec>192000 ||
        mix->nBlockAlign!=mix->nChannels*mix->wBitsPerSample/8) return 11;
    if (FAILED(client->Initialize(AUDCLNT_SHAREMODE_SHARED,AUDCLNT_STREAMFLAGS_LOOPBACK |
                                  AUDCLNT_STREAMFLAGS_EVENTCALLBACK,0,0,mix,nullptr)) ||
        !event.attach(client)) return 12;
    Com<IAudioCaptureClient> input;
    if (FAILED(client->GetService(__uuidof(IAudioCaptureClient),input.out())) ||
        FAILED(client->Start())) return 13;
    Converter converter(mix->nSamplesPerSec);
    std::vector<Frame> data;
    auto pipe=GetStdHandle(STD_OUTPUT_HANDLE);
    for (;;) {
        UINT32 next=0;
        if (FAILED(input->GetNextPacketSize(&next))) return 14;
        if (!next) {
            if (WaitForSingleObject(event.value,100)==WAIT_FAILED) return 17;
            continue;
        }
        BYTE* src=nullptr;
        UINT32 frames=0;
        DWORD flags=0;
        if (FAILED(input->GetBuffer(&src,&frames,&flags,nullptr,nullptr))) return 15;
        if (flags & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY) converter.reset();
        data.clear();
        for (UINT32 i=0;i<frames;++i) {
            float pair[2]={};
            if (src && !(flags & AUDCLNT_BUFFERFLAGS_SILENT)) {
                for (unsigned c=0;c<mix->nChannels;c++) {
                    auto index=i*mix->nChannels+c;
                    pair[c]=fp ? reinterpret_cast<const float*>(src)[index]
                               : reinterpret_cast<const std::int16_t*>(src)[index]/32768.f;
                }
            }
            converter.accept(pair[0],mix->nChannels==1 ? pair[0] : pair[1],data);
        }
        if (FAILED(input->ReleaseBuffer(frames))) return 16;
        if (!transfer(pipe,data.data(),data.size()*sizeof(Frame),true)) return 0;
    }
}

int render(IAudioClient* client,AudioEvent& event) {
    WAVEFORMATEX fmt{WAVE_FORMAT_PCM,2,rate,rate*4,4,16,0};
    DWORD flags=AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY |
                AUDCLNT_STREAMFLAGS_EVENTCALLBACK;
    if (FAILED(client->Initialize(AUDCLNT_SHAREMODE_SHARED,flags,200000,0,&fmt,nullptr)) ||
        !event.attach(client)) return 21;
    Com<IAudioRenderClient> output;
    UINT32 capacity=0;
    if (FAILED(client->GetService(__uuidof(IAudioRenderClient),output.out())) ||
        FAILED(client->GetBufferSize(&capacity)) || capacity<block) return 22;
    std::array<Frame,block> frame{};
    bool started=false;
    auto pipe=GetStdHandle(STD_INPUT_HANDLE);
    while (transfer(pipe,frame.data(),sizeof(frame),false)) {
        const auto deadline=GetTickCount64()+250;
        for (;;) {
            UINT32 pending=0;
            if (FAILED(client->GetCurrentPadding(&pending)) || pending>capacity ||
                GetTickCount64()>=deadline) return 23;
            if (capacity-pending>=block && pending<=block*2) break;
            if (WaitForSingleObject(event.value,100)==WAIT_FAILED) return 27;
        }
        BYTE* dest=nullptr;
        if (FAILED(output->GetBuffer(block,&dest))) return 24;
        std::memcpy(dest,frame.data(),sizeof(frame));
        if (FAILED(output->ReleaseBuffer(block,0))) return 25;
        if (!started) {
            if (FAILED(client->Start())) return 26;
            started=true;
        }
    }
    return 0;
}
int useEndpoint(bool source) {
    Com<IMMDeviceEnumerator> enumerator;
    Com<IMMDevice> device;
    AudioEvent event;
    Com<IAudioClient> client;
    if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_ALL,
                                __uuidof(IMMDeviceEnumerator),enumerator.out()))) return 30;
    if (FAILED(enumerator->GetDefaultAudioEndpoint(eRender,eMultimedia,&device.value))) return 31;
    if (FAILED(device->Activate(__uuidof(IAudioClient),CLSCTX_ALL,nullptr,client.out()))) return 32;
    int code=source ? capture(client.value,event) : render(client.value,event);
    client->Stop();
    return code;
}
}

int wmain(int argc,wchar_t** argv) {
    if (argc!=2) return 2;
    std::wstring mode(argv[1]);
    if (mode==L"--self-test") return audio::check();
    if (mode!=L"render" && mode!=L"loopback") return 2;
    if (FAILED(CoInitializeEx(nullptr,COINIT_MULTITHREADED))) return 3;
    int code=useEndpoint(mode==L"loopback");
    CoUninitialize();
    return code;
}
#else
int main(){return audio::check();}
#endif
