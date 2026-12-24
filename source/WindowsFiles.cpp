// User-started candidate. A real CF_HDROP stays owned by Explorer until the physical Drop.
// A receiving URL is resolved from an exact shell view and item. No clipboard or guessing.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef UNICODE
#define UNICODE
#endif
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <ole2.h>
#include <oleidl.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <exdisp.h>
#include <servprov.h>
#include <shlguid.h>
#include <uiautomation.h>
#include <gdiplus.h>
#include <algorithm>
#include <deque>
#include <mutex>
#include <cmath>
#include <cstdint>
#include <memory>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {
using std::string;
using std::wstring;
using std::vector;
using Id=long long;
constexpr UINT Command=WM_APP+1;
std::mutex commandLock;
std::deque<string> pendingCommands;

template<class T> struct Ref {
    T* value=nullptr;
    Ref()=default;
    Ref(const Ref&)=delete;
    Ref& operator=(const Ref&)=delete;
    ~Ref(){if(value)value->Release();}
    T* operator->() const {return value;}
    T** out(){return &value;}
    void** pp(){return reinterpret_cast<void**>(&value);}
    void take(Ref<T>& next) {
        if(value)value->Release();
        value=next.value;next.value=nullptr;
    }
};

string quote(const wstring& input) {
    if (input.empty()) return "\"\"";
    int len=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,input.c_str(),-1,nullptr,0,nullptr,nullptr);
    if (len<1) return "";
    string text(len,'\0');
    if (!WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,input.c_str(),-1,text.data(),len,nullptr,nullptr)) return "";
    text.pop_back();
    string out="\"";
    for(unsigned char c:text) {
        if(c<32) return "";
        if(c=='\\' || c=='"')out+='\\';
        out+=static_cast<char>(c);
    }
    return out+'"';
}

bool writeLine(const string& msg) {
    string body=msg+"\n";
    size_t offset=0;
    while(offset<body.size()) {
        DWORD n=0;
        if(!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE),body.data()+offset,
                static_cast<DWORD>(body.size()-offset),&n,nullptr)||!n) return false;
        offset+=n;
    }
    return true;
}

bool allowedPath(const wstring& path,bool folder) {
    if(path.size()<3 || path[1]!=L':' || path[2]!=L'\\' || path.find(L':',2)!=wstring::npos) return false;
    const auto root=path.substr(0,3);
    if(GetDriveTypeW(root.c_str())!=DRIVE_FIXED) return false;
    DWORD attr=GetFileAttributesW(path.c_str());
    if(attr==INVALID_FILE_ATTRIBUTES || attr&(FILE_ATTRIBUTE_REPARSE_POINT|FILE_ATTRIBUTE_OFFLINE|
       FILE_ATTRIBUTE_DEVICE|0x40000|0x400000)) return false;
    if(folder) return (attr&FILE_ATTRIBUTE_DIRECTORY)!=0;
    if(attr&FILE_ATTRIBUTE_DIRECTORY)return false;
    const auto dot=path.find_last_of(L'.');
    if(dot!=wstring::npos) {
        auto ext=path.substr(dot);
        for(auto bad:{L".lnk",L".scf",L".url",L".pif",L".webloc",L".alias"})
            if(!_wcsicmp(ext.c_str(),bad))return false;
    }
    return true;
}

vector<wstring> selection(IDataObject* obj) {
    vector<wstring> result;
    if(!obj) return result;
    FORMATETC format={CF_HDROP,nullptr,DVASPECT_CONTENT,-1,TYMED_HGLOBAL};
    STGMEDIUM medium{};
    if(obj->QueryGetData(&format)!=S_OK || FAILED(obj->GetData(&format,&medium)))return result;
    struct End {STGMEDIUM* m;~End(){ReleaseStgMedium(m);}} end{&medium};
    if(medium.tymed!=TYMED_HGLOBAL || !medium.hGlobal)return result;
    const auto data=static_cast<HDROP>(medium.hGlobal);
    const auto count=DragQueryFileW(data,0xffffffff,nullptr,0);
    if(!count || count>4096)return {};
    size_t total=0;
    for(UINT i=0;i<count;i++) {
        auto n=DragQueryFileW(data,i,nullptr,0);
        if(!n || n>32767 || (total+=n)>1500000)return {};
        wstring path(n+1,L'\0');
        if(DragQueryFileW(data,i,path.data(),n+1)!=n)return {};
        path.resize(n);
        if(!allowedPath(path,false))return {};
        result.push_back(std::move(path));
    }
    return result;
}

struct Target final:IDropTarget {
    LONG refs=1;
    Id seq=0;
    bool held=false,ready=false;
    vector<wstring> urls;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if(!out)return E_POINTER;
        if(id==IID_IUnknown || id==IID_IDropTarget) {
            *out=static_cast<IDropTarget*>(this);AddRef();return S_OK;
        }
        *out=nullptr;return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return InterlockedIncrement(&refs);}
    ULONG STDMETHODCALLTYPE Release() override {return InterlockedDecrement(&refs);}
    void cancel() {
        if(held) writeLine("[\"cancel\","+std::to_string(seq)+"]");
        held=ready=false;urls.clear();
    }
    HRESULT STDMETHODCALLTYPE DragEnter(IDataObject* obj,DWORD buttons,POINTL pos,DWORD* effect) override {
        cancel();
        bool ok=(*effect&DROPEFFECT_COPY) && (buttons&MK_LBUTTON) && !(buttons&MK_RBUTTON);
        *effect=DROPEFFECT_NONE;
        if(!ok)return S_OK;
        urls=selection(obj);
        if(urls.empty())return S_OK;
        seq=std::max<Id>(seq+1,GetTickCount64());
        auto y=std::clamp<Id>(10000LL*pos.y/std::max(1,GetSystemMetrics(SM_CYSCREEN)-1),0,10000);
        held=writeLine("[\"down\","+std::to_string(seq)+","+std::to_string(y)+","+std::to_string(urls.size())+"]");
        if(held)*effect=DROPEFFECT_COPY;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE DragOver(DWORD buttons,POINTL,DWORD* effect) override {
        *effect=(held && buttons&MK_LBUTTON && *effect&DROPEFFECT_COPY)?DROPEFFECT_COPY:DROPEFFECT_NONE;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE DragLeave() override {cancel();return S_OK;}
    HRESULT STDMETHODCALLTYPE Drop(IDataObject* obj,DWORD buttons,POINTL,DWORD* effect) override {
        bool ok=held && ready && !(buttons&MK_LBUTTON) && !(GetAsyncKeyState(VK_LBUTTON)&0x8000)
                 && (*effect&DROPEFFECT_COPY) && selection(obj)==urls;
        *effect=DROPEFFECT_NONE;
        if(!ok){cancel();return S_OK;}
        string line="[\"up\","+std::to_string(seq)+",[";
        bool first=true;
        for(auto& path:urls) {
            auto entry=quote(path);
            if(entry.empty()){cancel();return S_OK;}
            if(!first)line+=',';
            line+=entry;first=false;
        }
        if(writeLine(line+"]]"))*effect=DROPEFFECT_COPY;
        held=ready=false;urls.clear();
        return S_OK;
    }
};

wstring itemPath(IShellItem* item) {
    SFGAOF flags=0;
    if(!item || FAILED(item->GetAttributes(SFGAO_FOLDER|SFGAO_FILESYSTEM|SFGAO_LINK,&flags)) ||
        !(flags&SFGAO_FOLDER) || !(flags&SFGAO_FILESYSTEM) || flags&SFGAO_LINK)return {};
    PWSTR raw=nullptr;
    if(FAILED(item->GetDisplayName(SIGDN_FILESYSPATH,&raw)) || !raw)return {};
    wstring path(raw);CoTaskMemFree(raw);
    return allowedPath(path,true) ? path : wstring();
}

enum class Hit { unknown, background, item };
struct HitResult {Hit kind=Hit::unknown;wstring name;};

HitResult hitTest(POINT pos) {
    Ref<IUIAutomation> ui;
    if(FAILED(CoCreateInstance(__uuidof(CUIAutomation),nullptr,CLSCTX_INPROC_SERVER,
                               __uuidof(IUIAutomation),ui.pp())))return {};
    Ref<IUIAutomationElement> element;
    Ref<IUIAutomationTreeWalker> walker;
    if(FAILED(ui->ElementFromPoint(pos,element.out())) || !element.value ||
       FAILED(ui->get_ControlViewWalker(walker.out())) || !walker.value)return {};
    for(unsigned i=0;i<5;i++) {
        CONTROLTYPEID type=0;
        if(FAILED(element->get_CurrentControlType(&type)))return {};
        if(type==UIA_ListItemControlTypeId || type==UIA_DataItemControlTypeId) {
            BSTR text=nullptr;
            if(FAILED(element->get_CurrentName(&text)) || !text)return {};
            wstring name(text,SysStringLen(text));SysFreeString(text);
            return {Hit::item,name};
        }
        if(type==UIA_ListControlTypeId || type==UIA_DataGridControlTypeId)
            return {i==0?Hit::background:Hit::unknown,{}};
        if(type!=UIA_TextControlTypeId && type!=UIA_ImageControlTypeId &&
           type!=UIA_CustomControlTypeId && type!=UIA_GroupControlTypeId) return {};
        Ref<IUIAutomationElement> next;
        if(FAILED(walker->GetParentElement(element.value,next.out())) || !next.value)return {};
        element.take(next);
    }
    return {};
}

wstring viewPath(IDispatch* browser,HWND hit,const HitResult& selected,bool desktop=false) {
    Ref<IServiceProvider> services;
    Ref<IShellBrowser> shell;
    Ref<IShellView> view;
    Ref<IFolderView2> folder;
    HWND window=nullptr;
    if(!browser || FAILED(browser->QueryInterface(IID_IServiceProvider,services.pp())) ||
       FAILED(services->QueryService(SID_STopLevelBrowser,IID_IShellBrowser,shell.pp())) ||
       FAILED(shell->QueryActiveShellView(view.out())) || !view.value ||
       FAILED(view->GetWindow(&window)) || !window ||
       !(hit==window || IsChild(window,hit)) ||
       FAILED(view->QueryInterface(IID_IFolderView2,folder.pp())))return {};
    if(selected.kind==Hit::background) {
        // The Shell desktop can be a virtual merged view. Resolve the current user's
        // physical desktop only after the exact SWC_DESKTOP view owned the hit window.
        if(desktop) {
            PWSTR raw=nullptr;
            if(FAILED(SHGetKnownFolderPath(FOLDERID_Desktop,KF_FLAG_DONT_VERIFY,nullptr,&raw)) || !raw)return {};
            wstring path(raw);CoTaskMemFree(raw);
            return allowedPath(path,true) ? path : wstring();
        }
        Ref<IPersistFolder2> current;
        PIDLIST_ABSOLUTE id=nullptr;
        if(FAILED(folder->GetFolder(IID_IPersistFolder2,current.pp())) ||
           FAILED(current->GetCurFolder(&id)) || !id) return {};
        Ref<IShellItem> item;
        auto hr=SHCreateItemFromIDList(id,IID_IShellItem,item.pp());
        CoTaskMemFree(id);
        return SUCCEEDED(hr)?itemPath(item.value):wstring();
    }
    if(selected.kind!=Hit::item || selected.name.empty())return {};
    // Match an actual shell item, never append arbitrary UI text to a guessed path.
    int count=0;
    if(FAILED(folder->ItemCount(SVGIO_ALLVIEW,&count)) || count<1 || count>4096)return {};
    wstring unique;
    bool found=false;
    for(int i=0;i<count;i++) {
        Ref<IShellItem> item;
        if(FAILED(folder->GetItem(i,IID_IShellItem,item.pp())) || !item.value)return {};
        PWSTR name=nullptr;
        if(FAILED(item->GetDisplayName(SIGDN_NORMALDISPLAY,&name)) || !name)return {};
        bool matches=selected.name==name;
        CoTaskMemFree(name);
        if(matches) {
            if(found)return {};
            found=true;
            unique=itemPath(item.value);
        }
    }
    return unique;
}

wstring destination(POINT pos) {
    POINT observed{};
    if(!GetCursorPos(&observed) || observed.x!=pos.x || observed.y!=pos.y)return {};
    HWND hit=WindowFromPoint(pos);
    if(!hit)return {};
    auto selected=hitTest(pos);
    if(selected.kind==Hit::unknown)return {};
    Ref<IShellWindows> windows;
    if(FAILED(CoCreateInstance(CLSID_ShellWindows,nullptr,CLSCTX_ALL,IID_IShellWindows,windows.pp())))return {};
    VARIANT root,location;
    VariantInit(&root);VariantInit(&location);
    location.vt=VT_I4;location.lVal=CSIDL_DESKTOP;
    LONG hwnd=0;
    Ref<IDispatch> desktop;
    if(SUCCEEDED(windows->FindWindowSW(&location,&root,SWC_DESKTOP,&hwnd,SWFO_NEEDDISPATCH,desktop.out()))) {
        auto path=viewPath(desktop.value,hit,selected,true);
        if(!path.empty())return path;
    }
    LONG n=0;
    if(FAILED(windows->get_Count(&n)) || n>128)return {};
    for(LONG i=0;i<n;i++) {
        VARIANT index;VariantInit(&index);index.vt=VT_I4;index.lVal=i;
        Ref<IDispatch> browser;
        if(FAILED(windows->Item(index,browser.out())))continue;
        auto path=viewPath(browser.value,hit,selected);
        if(!path.empty())return path;
    }
    return {};
}

struct Halo {
    HWND window=nullptr;
    bool left=false;
    int width=0,height=0;
    Id id=0;
    POINT position{},origin{};
    bool entered=false,copying=false;
    unsigned count=0,completed=0,skipped=0,percent=0;
    unsigned long long total=0,written=0;
    ULONGLONG burst=0,releaseAt=0;
    static constexpr int W=302,H=220;

    void hide() {
        id=0;burst=0;copying=false;entered=false;
        ShowWindow(window,SW_HIDE);
    }
    void cancel() {
        if(id && !burst)writeLine("[\"cancel\","+std::to_string(id)+"]");
        hide();
    }
    void draw() {
        using namespace Gdiplus;
        if(!id)return;
        const auto now=GetTickCount64();
        const float t=burst?std::min(1.f,float(now-burst)/320.f):0.f;
        if(t>=1){hide();return;}
        const int ox=std::clamp<int>(position.x-W/2,0,width-W);
        const int oy=std::clamp<int>(position.y-H/2,0,height-H);
        const int x=position.x-ox,y=position.y-oy;
        HDC dc=CreateCompatibleDC(nullptr);
        BITMAPINFO info{};info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);
        info.bmiHeader.biWidth=W;info.bmiHeader.biHeight=-H;
        info.bmiHeader.biPlanes=1;info.bmiHeader.biBitCount=32;
        void* bits=nullptr;
        HBITMAP image=CreateDIBSection(dc,&info,DIB_RGB_COLORS,&bits,nullptr,0);
        if(!image||!bits){DeleteDC(dc);return;}
        HGDIOBJ previous=SelectObject(dc,image);
        {
            Bitmap frame(W,H,W*4,PixelFormat32bppPARGB,static_cast<BYTE*>(bits));
            Graphics g(&frame);
            g.SetSmoothingMode(SmoothingModeAntiAlias);
            g.SetTextRenderingHint(TextRenderingHintAntiAliasGridFit);
            g.Clear(Color(0,0,0,0));
            auto opacity=[t](int a){return static_cast<BYTE>(a*(1-t));};
            int r=26+int(13*t);
            Rect circle(x-r,y-r,2*r,2*r);
            LinearGradientBrush glass(circle,Color(opacity(214),168,226,255),Color(opacity(145),103,65,241),87.f);
            g.FillEllipse(&glass,circle);
            Pen rim(Color(opacity(234),124,80,255),3);
            Pen shine(Color(opacity(240),243,249,255),2);
            Pen blue(Color(opacity(248),49,155,255),3);
            g.DrawEllipse(&rim,circle);
            g.DrawArc(&shine,circle,204,116);
            g.DrawArc(&blue,circle,78,116);
            if(copying && percent)g.DrawArc(&blue,Rect(x-r-4,y-r-4,2*r+8,2*r+8),-90.f,percent*3.6f);
            StringFormat center;
            center.SetAlignment(StringAlignmentCenter);
            center.SetLineAlignment(StringAlignmentCenter);
            Font font(L"Segoe UI",14,FontStyleBold,UnitPixel);
            SolidBrush white(Color(255,255,255,255));
            if(burst) {
                for(int i=0;i<11;i++) {
                    const auto a=6.28318530718*i/11;
                    const auto d=26+(22+(i%3)*7)*t;
                    SolidBrush dot(i%2==0?Color(opacity(245),64,151,255):Color(opacity(245),151,80,255));
                    g.FillEllipse(&dot,x+int(d*std::cos(a))-2,y+int(d*std::sin(a))-2,5,5);
                }
            } else {
                wstring label=count>1?std::to_wstring(count):copying?std::to_wstring(percent)+L"%":L"+";
                g.DrawString(label.c_str(),-1,&font,PointF(float(x),float(y)),&center,&white);
            }
            if(copying && !burst && (count>1 || total>8*1024*1024 || now-releaseAt>280)) {
                const int top=y>=108?y-102:y+38;
                SolidBrush panel(Color(240,25,30,53));
                SolidBrush track(Color(255,67,78,103));
                SolidBrush active(Color(255,71,153,255));
                g.FillRectangle(&panel,8,top,286,56);
                g.FillRectangle(&track,24,top+39,254,5);
                g.FillRectangle(&active,24,top+39,int(254*percent/100),5);
                wchar_t text[120]{};
                swprintf(text,120,L"%u/%u   ·   %.1f / %.1f MiB   ·   %u%%",completed+skipped,count,written/1048576.0,total/1048576.0,percent);
                g.DrawString(text,-1,&font,PointF(151.f,float(top+20)),&center,&white);
            }
            g.Flush();
        }
        POINT where={ox,oy},zero={};
        SIZE size={W,H};
        BLENDFUNCTION blend={AC_SRC_OVER,0,255,AC_SRC_ALPHA};
        UpdateLayeredWindow(window,nullptr,&where,&size,dc,&zero,0,&blend,ULW_ALPHA);
        SelectObject(dc,previous);DeleteObject(image);DeleteDC(dc);
        ShowWindow(window,SW_SHOWNOACTIVATE);
    }
    void command(const string& text) {
        std::istringstream line(text);
        string op;Id token=0;
        if(!(line>>op>>token) || token<=0)return;
        if(op=="show") {
            int relative=0;unsigned n=0;
            if(!(line>>relative>>n) || relative<0 || relative>10000 || !n || n>4096)return;
            hide();
            width=GetSystemMetrics(SM_CXSCREEN);height=GetSystemMetrics(SM_CYSCREEN);
            if(width<W || height<H)return;
            origin={left?width-3:2,static_cast<LONG>((height-1)*relative/10000)};
            position=origin;
            id=token;count=n;completed=skipped=percent=0;total=written=0;releaseAt=0;
            if(!SetCursorPos(position.x,position.y)){cancel();return;}
            draw();
            writeLine("[\"ready\","+std::to_string(id)+"]");
            return;
        }
        if(id!=token)return;
        if(op=="stop") {hide();return;}
        if(op=="move" && !copying) {
            int dx,dy;
            if(!(line>>dx>>dy) || dx < -16384 || dx>16384 || dy < -16384 || dy>16384){cancel();return;}
            position.x=std::clamp<int>(position.x+dx,0,width-1);
            position.y=std::clamp<int>(position.y+dy,0,height-1);
            if(std::abs(position.x-origin.x)>=18)entered=true;
            if(!SetCursorPos(position.x,position.y)){cancel();return;}
        } else if(op=="release" && !copying) {
            if(!entered){cancel();return;}
            copying=true;releaseAt=GetTickCount64();
            HWND before=WindowFromPoint(position);
            auto path=destination(position);
            POINT current{};
            if(!before || WindowFromPoint(position)!=before || !GetCursorPos(&current) ||
               current.x!=position.x || current.y!=position.y){cancel();return;}
            auto encoded=quote(path);
            if(path.empty() || encoded.empty()){cancel();return;}
            writeLine("[\"folder\","+std::to_string(id)+","+encoded+"]");
        } else if(op=="progress" && copying) {
            if(!(line>>total>>written>>count>>completed>>skipped>>percent) || percent>100 ||
                skipped+completed>count || written>total){cancel();return;}
        } else if(op=="finish" && copying) {
            BOOL animate=TRUE;
            SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION,0,&animate,0);
            if(!(line>>completed>>skipped) || skipped || completed!=count || !animate){hide();return;}
            burst=GetTickCount64();
        }
        draw();
    }
};

struct Application {
    bool source=false,left=false;
    Target target;
    Halo halo;
    void command(const string& text) {
        if(!source){halo.command(text);return;}
        std::istringstream read(text);
        string op;Id id=0;
        if(!(read>>op>>id) || id!=target.seq)return;
        if(op=="armed" && target.held)target.ready=true;
        if(op=="stop")target.cancel();
    }
    void tick(HWND window) {
        if(!source) {
            if(halo.id && !halo.burst && ((GetAsyncKeyState(VK_ESCAPE)|GetAsyncKeyState(VK_F12))&0x8000))halo.cancel();
            if(halo.burst)halo.draw();
            return;
        }
        if(target.held)return;
        POINT cursor{};
        int width=GetSystemMetrics(SM_CXSCREEN),height=GetSystemMetrics(SM_CYSCREEN);
        bool show=(GetAsyncKeyState(VK_LBUTTON)&0x8000) && GetCursorPos(&cursor) &&
                  cursor.y>=0 && cursor.y<height && cursor.x>=0 && cursor.x<width &&
                  (left?cursor.x<64:cursor.x>=width-64);
        if(show && !IsWindowVisible(window))
            SetWindowPos(window,HWND_TOPMOST,left?0:width-6,0,6,height,SWP_NOACTIVATE|SWP_SHOWWINDOW);
        else if(!show && IsWindowVisible(window)) ShowWindow(window,SW_HIDE);
    }
};

LRESULT CALLBACK dispatch(HWND window,UINT msg,WPARAM w,LPARAM l) {
    auto* app=reinterpret_cast<Application*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    if(msg==WM_NCCREATE) {
        auto* data=reinterpret_cast<CREATESTRUCTW*>(l);
        SetWindowLongPtrW(window,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(data->lpCreateParams));
    } else if(msg==Command && app) {
        string line;
        {
            std::lock_guard<std::mutex> lock(commandLock);
            if(pendingCommands.empty())return 0;
            line=std::move(pendingCommands.front());
            pendingCommands.pop_front();
        }
        app->command(line);
        return 0;
    } else if(msg==WM_TIMER && app) {app->tick(window);return 0;}
    else if(msg==WM_DISPLAYCHANGE || msg==WM_CLOSE) {PostQuitMessage(0);return 0;}
    return DefWindowProcW(window,msg,w,l);
}

void commands(HWND window) {
    string partial;
    char block[512];DWORD count=0;
    while(ReadFile(GetStdHandle(STD_INPUT_HANDLE),block,sizeof(block),&count,nullptr) && count) {
        for(DWORD i=0;i<count;i++) {
            if(block[i]=='\n') {
                std::lock_guard<std::mutex> lock(commandLock);
                if(pendingCommands.size()>=256){PostMessageW(window,WM_CLOSE,0,0);return;}
                pendingCommands.push_back(partial);
                PostMessageW(window,Command,0,0);
                partial.clear();
            } else if(partial.size()<512) partial+=block[i];
            else {PostMessageW(window,WM_CLOSE,0,0);return;}
        }
    }
    PostMessageW(window,WM_CLOSE,0,0);
}

int run(bool source,bool left) {
    Application app;
    app.source=source;app.left=left;app.halo.left=left;
    auto instance=GetModuleHandleW(nullptr);
    WNDCLASSW type{};
    type.lpfnWndProc=dispatch;type.hInstance=instance;type.lpszClassName=L"dedge-file-drag";
    type.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    if(!RegisterClassW(&type))return 5;
    DWORD ex=WS_EX_TOPMOST|WS_EX_LAYERED|WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE;
    if(!source)ex|=WS_EX_TRANSPARENT;
    auto window=CreateWindowExW(ex,type.lpszClassName,L"",WS_POPUP,0,0,1,1,
                                  nullptr,nullptr,instance,&app);
    if(!window)return 6;
    app.halo.window=window;
    if(source) {
        SetLayeredWindowAttributes(window,0,2,LWA_ALPHA);
        if(FAILED(RegisterDragDrop(window,&app.target))) {DestroyWindow(window);return 7;}
    }
    std::thread(commands,window).detach();
    SetTimer(window,1,15,nullptr);
    MSG message{};
    while(GetMessageW(&message,nullptr,0,0)>0) {
        TranslateMessage(&message);DispatchMessageW(&message);
    }
    if(source)RevokeDragDrop(window);
    DestroyWindow(window);
    return 0;
}
}

int wmain(int argc,wchar_t** argv) {
    if(argc==2 && wstring(argv[1])==L"--self-test") {
        return quote(L"hello\\a")=="\"hello\\\\a\"" && quote(L"bad\nname").empty()?0:1;
    }
    if(argc!=3)return 2;
    wstring mode(argv[1]),side(argv[2]);
    if((mode!=L"source" && mode!=L"sink") || (side!=L"left" && side!=L"right"))return 2;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if(FAILED(OleInitialize(nullptr)))return 3;
    Gdiplus::GdiplusStartupInput input;
    ULONG_PTR token=0;
    if(Gdiplus::GdiplusStartup(&token,&input,nullptr)!=Gdiplus::Ok){OleUninitialize();return 4;}
    const int rc=run(mode==L"source",side==L"left");
    Gdiplus::GdiplusShutdown(token);
    OleUninitialize();
    return rc;
}
