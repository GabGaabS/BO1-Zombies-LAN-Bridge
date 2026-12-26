// Optional Windows diagnostic for one loopback or private PC invitation trial. No ETL, packet payload,
// process memory or system-wide change. Build with the Windows 11 SDK.
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <iphlpapi.h>
#include <evntrace.h>
#include <evntcons.h>
#include <atomic>
#include <thread>
#include <memory>
#include <vector>
#include <cstdio>
#include <cstring>

namespace {
constexpr GUID afd{0xe53c6823,0x7bb8,0x44bb,{0x90,0xdc,0x3f,0x86,0x09,0x0d,0x48,0xa6}};
constexpr GUID network{0x7dd42a49,0x5329,0x4832,{0x8d,0xfd,0x43,0xd9,0x79,0x15,0x3a,0x88}};
constexpr USHORT receiveEvent=1009, receiveMsgEvent=1015;
constexpr USHORT receivePlain=1004, receiveFromPlain=1006, receiveMsgPlain=1012;
constexpr USHORT indicationEvent=3004, dropEvent=1033, udpReceiveEvent=43;
constexpr ULONGLONG winsockKeywords=4|8, udpKeyword=16;
constexpr ULONG loopback=0x0100007f; // 127.0.0.1 in a Windows sockaddr_in
std::atomic<bool> interrupted{false}, finished{false};
BOOL WINAPI interrupt(DWORD action) {
    interrupted=true;
    if(action==CTRL_CLOSE_EVENT || action==CTRL_SHUTDOWN_EVENT || action==CTRL_LOGOFF_EVENT)
        for(int i=0;i<80 && !finished;++i) Sleep(50);
    return TRUE;
}

// AFD sometimes omits the sender. Compare only the opaque endpoint token
// from a matching indication within this observation. Never follow or print it.
// The event callback runs on one consumer thread, read these after joining it.
struct EndpointReads {
    ULONGLONG token=0;
    unsigned attempts=0, completed=0, errors=0, size16=0;
    bool ambiguous=false;
    void note(ULONGLONG value) {
        if(!value) return;
        if(token && token!=value) ambiguous=true;
        token=value;
    }
    void observe(ULONGLONG value,DWORD operation,DWORD length,DWORD status) {
        if(!value || value!=token || ambiguous) return;
        if(operation==0) ++attempts;
        if(operation==1 && status) ++errors;
        if(operation==1 && !status) {
            ++completed;
            if(length==16) ++size16;
        }
    }
};

struct Counts {
    EndpointReads endpoint;
    std::atomic<unsigned> settings{0}, session{0}, other{0}, unattributed{0};
    std::atomic<unsigned> udp{0}, indicated{0}, dropped{0};
    void add(bool game, DWORD length) {
        if(!game) ++unattributed;
        else if(length==14) ++settings;
        else if(length==16) ++session;
        else ++other;
    }
    void report(const char* role) const {
        printf("%s: 14B=%u 16B=%u other_sizes=%u unattributed=%u udp=%u indicated=%u dropped=%u\n",role,
               settings.load(),session.load(),other.load(),unattributed.load(),
               udp.load(),indicated.load(),dropped.load());
        printf("%s endpoint: known=%u ambiguous=%u attempts=%u completed=%u size16=%u errors=%u\n",
               role,unsigned(endpoint.token!=0),unsigned(endpoint.ambiguous),endpoint.attempts,
               endpoint.completed,endpoint.size16,endpoint.errors);
    }
};

struct Watch {
    DWORD process=0;
    ULONG local=0, guest=0;
    bool connectedControl=false;
    unsigned otherDestination=0, otherSource=0;
    USHORT port=0, controlPort=0, calibrationPort=0, sinkPort=0; // network byte order
    std::atomic<unsigned> small{0}, large{0};
    Counts trial, control, calibration;
    std::atomic<bool> consumerEnded{false};
    Counts* source(ULONG from, USHORT src, USHORT dst=0) {
        if(!src) return nullptr;
        if(guest && from==guest) {
            // AFD identifies the peer, not the local port. Kernel-Network
            // separately checks the complete UDP tuple for this invitation.
            if(src==htons(3074)) {
                if(!dst || dst==htons(3074)) return &trial;
                ++otherDestination;
            } else if(dst==htons(3074)) ++otherSource;
            return nullptr;
        }
        if(from!=loopback) return nullptr;
        if(src==calibrationPort && (!dst || dst==sinkPort)) return &calibration;
        if(guest) return nullptr;
        if(src==controlPort && (!dst || dst==htons(28964))) return &control;
        if(src==port && (!dst || dst==htons(3074) ||
                         (!controlPort && !connectedControl && dst==htons(28964)))) return &trial;
        return nullptr;
    }
};

// Local manifest AFD 1009 and 1015 v0: two DWORDs, two pointers, one DWORD,
// one pointer, BufferLength, Status, AddressLen and the source sockaddr.
// Compare the endpoint as an opaque token. No pointer is dereferenced,
// printed or persisted.
void WINAPI receive(EVENT_RECORD* ev) {
    auto& h=ev->EventHeader;
    auto& w=*static_cast<Watch*>(ev->UserContext);
    if(h.EventDescriptor.Version || !ev->UserData) return;
    auto data=static_cast<const unsigned char*>(ev->UserData);
    auto word=[&](size_t pos){ DWORD n; memcpy(&n,data+pos,sizeof n); return n; };
    const USHORT id=h.EventDescriptor.Id;
    // Kernel-Network UDPIP v0 identifies both ports. It is not a Winsock read.
    if(id==udpReceiveEvent && IsEqualGUID(h.ProviderId,network)) {
        if(ev->UserDataLength<20) return;
        const ULONG from=word(12), to=word(8);
        if(!(from==loopback && to==loopback) && !(w.guest && from==w.guest && to==w.local)) return;
        USHORT dst,src;
        memcpy(&dst,data+16,sizeof dst);
        memcpy(&src,data+18,sizeof src);
        if(!dst) return;
        if(auto c=w.source(from,src,dst)) ++c->udp;
        return;
    }
    if(!IsEqualGUID(h.ProviderId,afd)) return;
    const bool read=id==receiveEvent || id==receiveMsgEvent;
    const bool plain=id==receivePlain || id==receiveFromPlain || id==receiveMsgPlain;
    if(!read && !plain && id!=indicationEvent && id!=dropEvent) return;
    const bool is32=(h.Flags & EVENT_HEADER_FLAG_32_BIT_HEADER)!=0;
    const bool is64=(h.Flags & EVENT_HEADER_FLAG_64_BIT_HEADER)!=0;
    if(is32==is64) return;
    // AFD data indication and drop omit BufferCount and Status.
    const size_t width=is32?4:8;
    const size_t offset=((read || plain)?12:8)+3*width;
    if(ev->UserDataLength<offset+8) return;
    ULONGLONG endpoint=0;
    memcpy(&endpoint,data+8+width,width);
    if(plain) {
        if(w.process && h.ProcessId==w.process) {
            for(auto c : {&w.trial,&w.control})
                c->endpoint.observe(endpoint,word(0),word(offset),word(offset+4));
        }
        return;
    }
    const size_t address=offset+(read?12:8);
    if(ev->UserDataLength<address+sizeof(sockaddr_in)+(id==dropEvent?4:0) ||
       word(address-4)!=sizeof(sockaddr_in)) return;
    if(read && (word(0)!=1 || word(offset+4)!=0)) return;
    sockaddr_in peer{};
    memcpy(&peer,data+address,sizeof peer);
    if(peer.sin_family!=AF_INET) return;
    auto c=w.source(peer.sin_addr.s_addr,peer.sin_port);
    if(!c) return;
    if(id==indicationEvent) {
        ++c->indicated;
        c->endpoint.note(endpoint);
        return;
    }
    if(id==dropEvent) { ++c->dropped; return; }
    const bool own=h.ProcessId==GetCurrentProcessId();
    DWORD length=word(offset);
    if(own && c==&w.calibration) {
        if(length==16) ++w.small;
        if(length==37) ++w.large;
    } else if(!own && c!=&w.calibration) {
        c->add(h.ProcessId==w.process,length);
    }
}

// A successful calibration must distinguish actual read sizes from buffer size.
struct LocalSocket {
    SOCKET fd=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
    sockaddr_in address{};
    ~LocalSocket(){ if(fd!=INVALID_SOCKET) closesocket(fd); }
    bool prepare() {
        int size=sizeof address;
        const int yes=1, timeout=800;
        address.sin_family=AF_INET;
        address.sin_addr.s_addr=loopback;
        return fd!=INVALID_SOCKET &&
            !setsockopt(fd,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,reinterpret_cast<const char*>(&yes),sizeof yes) &&
            !setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,reinterpret_cast<const char*>(&timeout),sizeof timeout) &&
            !bind(fd,reinterpret_cast<sockaddr*>(&address),size) &&
            !getsockname(fd,reinterpret_cast<sockaddr*>(&address),&size);
    }
};

bool calibration(Watch& w,const LocalSocket& from,const LocalSocket& to) {
    for(int n : {16,37}) {
        char zeros[64]{}, buffer[128]{};
        sockaddr_in peer{}; int size=sizeof peer;
        if(sendto(from.fd,zeros,n,0,reinterpret_cast<const sockaddr*>(&to.address),sizeof to.address)!=n ||
           recvfrom(to.fd,buffer,sizeof buffer,0,reinterpret_cast<sockaddr*>(&peer),&size)!=n ||
           peer.sin_addr.s_addr!=loopback || peer.sin_port!=from.address.sin_port) return false;
    }
    auto complete=[&] {
        return w.small==1 && w.large==1 && (!(w.controlPort || w.guest || w.connectedControl) ||
            (w.calibration.udp==2 && w.calibration.indicated==2 && !w.calibration.dropped));
    };
    for(int i=0;i<40 && !interrupted && !w.consumerEnded && !complete();++i) Sleep(100);
    return !interrupted && !w.consumerEnded && complete();
}

struct Owners { DWORD game=0, selector=0; };
Owners owners(USHORT port, USHORT controlPort, USHORT gamePort=28964) {
    DWORD bytes=0;
    std::vector<BYTE> rows;
    for(unsigned attempt=0;;++attempt) {
        DWORD status=GetExtendedUdpTable(rows.empty()?nullptr:rows.data(),&bytes,FALSE,AF_INET,UDP_TABLE_OWNER_PID,0);
        if(!status && !rows.empty()) break;
        if(status!=ERROR_INSUFFICIENT_BUFFER || attempt>=3 || !bytes) return {};
        rows.resize(bytes);
    }
    auto table=reinterpret_cast<const MIB_UDPTABLE_OWNER_PID*>(rows.data());
    DWORD session=0, discovery=0, relay=0, control=0;
    for(DWORD i=0;i<table->dwNumEntries;++i) {
        const auto& row=table->table[i];
        DWORD* slot=nullptr;
        const auto localPort=static_cast<USHORT>(row.dwLocalPort);
        if(localPort==htons(3074) || localPort==htons(gamePort)) {
            if(row.dwLocalAddr) return {};
            slot=localPort==htons(3074)?&session:&discovery;
        } else if(localPort==port || (controlPort && localPort==controlPort)) {
            if(row.dwLocalAddr!=loopback) return {};
            slot=localPort==port?&relay:&control;
        }
        if(slot) {
            if(*slot || !row.dwOwningPid) return {};
            *slot=row.dwOwningPid;
        }
    }
    // Return a known game with selector zero only for normal relay closure.
    // An ambiguous or unavailable snapshot must never end the trial as a success.
    if(!session || session!=discovery || relay==session || (controlPort && control!=relay)) return {};
    return {session,relay};
}

struct Properties {
    EVENT_TRACE_PROPERTIES props{};
    wchar_t room[128]{};
    Properties(){
        props.Wnode.BufferSize=sizeof *this;
        props.Wnode.Flags=WNODE_FLAG_TRACED_GUID;
        props.Wnode.ClientContext=1;
        props.LogFileMode=EVENT_TRACE_REAL_TIME_MODE|EVENT_TRACE_NO_PER_PROCESSOR_BUFFERING;
        props.FlushTimer=1;
        props.LoggerNameOffset=sizeof props;
    }
};

bool privatePair(ULONG local,ULONG guest) {
    const ULONG a=ntohl(local), b=ntohl(guest);
    auto valid=[](ULONG ip){return (ip&255)!=0 && (ip&255)!=255;};
    return valid(a) && valid(b) && a!=b && (a>>8)==(b>>8) &&
        ((a>>24)==10 || (a>>20)==0xac1 || (a>>16)==0xc0a8);
}

// The unprivileged selector creates a pagefile-backed mailbox. The observer
// writes only these counters, after normal shutdown. Never map game memory.
bool sendReport(const Watch& w,DWORD pid) {
    wchar_t name[96];
    swprintf_s(name,L"Local\\BO1-Report-%lu-%u",pid,unsigned(ntohs(w.port)));
    HANDLE mapping=OpenFileMappingW(FILE_MAP_WRITE,FALSE,name);
    if(!mapping) return false;
    const auto& c=w.trial;
    const auto& e=c.endpoint;
    const DWORD values[]={1,c.udp.load(),c.indicated.load(),c.dropped.load(),
        c.settings.load()+c.session.load()+c.other.load(),c.unattributed.load(),
        w.otherDestination,w.otherSource,c.session.load(),DWORD(e.token!=0),DWORD(e.ambiguous),
        e.attempts,e.completed,e.size16,e.errors};
    void* view=MapViewOfFile(mapping,FILE_MAP_WRITE,0,0,sizeof values);
    if(view) {
        // The selector polls the first word. Publish it only after the
        // complete set of counters is visible to the other process.
        auto out=static_cast<DWORD*>(view);
        memcpy(out+1,values+1,sizeof values-sizeof(DWORD));
        InterlockedExchange(reinterpret_cast<volatile LONG*>(out),static_cast<LONG>(values[0]));
        UnmapViewOfFile(view);
    }
    CloseHandle(mapping);
    return view!=nullptr;
}

int observe(USHORT port, USHORT controlPort, ULONG local, ULONG guest, bool connectedControl, bool consoleTrial) {
    Watch w; w.port=port; w.controlPort=controlPort;
    w.local=local; w.guest=guest;
    w.connectedControl=connectedControl;
    const bool connected=guest || connectedControl;
    auto snapshot=[&]{return owners(port,controlPort,connected?28960:28964);};
    Owners initial{};
    std::unique_ptr<void,decltype(&CloseHandle)> gate(nullptr,CloseHandle);
    if(port) {
        initial=snapshot();
        if(!initial.game || !initial.selector) { puts("STOP: expected ports or selector unavailable."); return 2; }
        HANDLE game=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,initial.game);
        wchar_t file[MAX_PATH]{}; DWORD len=MAX_PATH;
        if(!game) return 2;
        const bool ok=QueryFullProcessImageNameW(game,0,file,&len) && wcsrchr(file,L'\\') &&
            !_wcsicmp(wcsrchr(file,L'\\')+1,L"plutonium-bootstrapper-win32.exe");
        CloseHandle(game);
        if(!ok) return 2;
        w.process=initial.game;
        wchar_t signalName[96];
        if(consoleTrial)
            swprintf_s(signalName,L"Local\\BO1-Console-%lu-%u",initial.selector,unsigned(ntohs(port)));
        else if(connectedControl)
            swprintf_s(signalName,L"Local\\BO1-Local-%lu-%u",initial.selector,unsigned(ntohs(port)));
        else if(guest)
            swprintf_s(signalName,L"Local\\BO1-Invite-%lu-%u",initial.selector,unsigned(ntohs(port)));
        else if(controlPort)
            swprintf_s(signalName,L"Local\\BO1-Pair-%lu-%u-%u",initial.selector,
                       unsigned(ntohs(port)),unsigned(ntohs(controlPort)));
        else swprintf_s(signalName,L"Local\\BO1-Receive-%lu-%u",initial.selector,unsigned(ntohs(port)));
        gate.reset(OpenEventW(EVENT_MODIFY_STATE,FALSE,signalName));
        if(!gate) { puts("STOP: no matching selector awaiting calibration."); return 2; }
    }
    LocalSocket source,sink;
    if(!source.prepare() || !sink.prepare()) return 3;
    w.calibrationPort=source.address.sin_port;
    w.sinkPort=sink.address.sin_port;
    Properties trace;
    wchar_t name[96];
    swprintf_s(name,L"BO1-LAN-Receive-%lu",GetCurrentProcessId());
    TRACEHANDLE session=0;
    ULONG err=StartTraceW(&session,name,&trace.props);
    if(err) { printf("StartTrace error %lu\n",err); return 4; }
    EVENT_TRACE_LOGFILEW input{};
    input.LoggerName=name;
    input.ProcessTraceMode=PROCESS_TRACE_MODE_EVENT_RECORD|PROCESS_TRACE_MODE_REAL_TIME;
    input.Context=&w;
    input.EventRecordCallback=receive;
    TRACEHANDLE reader=OpenTraceW(&input);
    std::thread consumer;
    ULONG consumed=ERROR_INVALID_HANDLE;
    bool ready=false,expired=false;
    try {
        if(reader==INVALID_PROCESSTRACE_HANDLE) err=GetLastError();
        else {
            consumer=std::thread([&]{
                consumed=ProcessTrace(&reader,1,nullptr,nullptr);
                w.consumerEnded=true;
            });
            struct IdFilter { BOOLEAN include, reserved; USHORT count, ids[7]; };
            static_assert(offsetof(IdFilter,ids)==offsetof(EVENT_FILTER_EVENT_ID,Events));
            IdFilter ids{TRUE,0,7,{receiveEvent,receiveMsgEvent,indicationEvent,dropEvent,
                                    receivePlain,receiveFromPlain,receiveMsgPlain}};
            EVENT_FILTER_DESCRIPTOR filter{reinterpret_cast<ULONGLONG>(&ids),sizeof ids,EVENT_FILTER_TYPE_EVENT_ID};
            ENABLE_TRACE_PARAMETERS params{};
            params.Version=ENABLE_TRACE_PARAMETERS_VERSION_2;
            params.EnableFilterDesc=&filter;
            params.FilterDescCount=1;
            err=EnableTraceEx2(session,&afd,EVENT_CONTROL_CODE_ENABLE_PROVIDER,TRACE_LEVEL_INFORMATION,
                               winsockKeywords,0,2000,&params);
            if(!err) {
                EVENT_FILTER_EVENT_ID udpIds{TRUE,0,1,{udpReceiveEvent}};
                filter.Ptr=reinterpret_cast<ULONGLONG>(&udpIds);
                filter.Size=sizeof udpIds;
                err=EnableTraceEx2(session,&network,EVENT_CONTROL_CODE_ENABLE_PROVIDER,TRACE_LEVEL_INFORMATION,
                                   udpKeyword,0,2000,&params);
            }
            if(!err) ready=calibration(w,source,sink);
            if(ready && port) {
                auto bound=snapshot();
                ready=bound.game==initial.game && bound.selector==initial.selector && SetEvent(gate.get());
            }
            if(ready && port) {
                puts("READY: calibration OK. Wait for the selector to announce readiness.");
                fflush(stdout);
                const auto deadline=GetTickCount64()+((consoleTrial || guest)?90000:connectedControl?30000:120000);
                bool closed=false;
                while(!interrupted && !w.consumerEnded) {
                    if(GetTickCount64()>=deadline) { expired=true; break; }
                    auto current=snapshot();
                    if(current.game!=initial.game) break;
                    if(!current.selector) { closed=true; break; }
                    if(current.selector!=initial.selector) break;
                    Sleep(500);
                }
                ready=closed && !w.consumerEnded;
            }
        }
    } catch(...) { ready=false; }
    // Stop only this process's session. Let the realtime reader drain its final buffer.
    Properties finalStats;
    ULONG stopped=ControlTraceW(session,nullptr,&finalStats.props,EVENT_TRACE_CONTROL_STOP);
    if(reader!=INVALID_PROCESSTRACE_HANDLE) {
        if(!stopped && consumer.joinable()) consumer.join();
        CloseTrace(reader);
        if(consumer.joinable()) consumer.join();
    }
    if(stopped) { printf("ETW stop failed %lu. Check session %ls\n",stopped,name); return 5; }
    if(err || consumed || !ready || interrupted || w.small!=1 || w.large!=1 ||
       ((controlPort || connected) && (w.calibration.udp!=2 || w.calibration.indicated!=2 || w.calibration.dropped)) ||
       finalStats.props.EventsLost || finalStats.props.RealTimeBuffersLost) {
        printf("INCONCLUSIVE: setup=%lu consumer=%lu calibration=%u,%u timeout=%d. Do not infer game reception.\n",
               err,consumed,w.small.load(),w.large.load(),int(expired));
        return 6;
    }
    printf("Calibration: udp=%u indicated=%u dropped=%u\n",w.calibration.udp.load(),
           w.calibration.indicated.load(),w.calibration.dropped.load());
    if(!port) { puts("Calibration OK: two distinct local receive sizes. No game observed."); return 0; }
    if(connected) {
        w.trial.report(consoleTrial?"Console relay":connectedControl?"Local control":"PC invitation");
        printf("Other destinations=%u other sources=%u\n",w.otherDestination,w.otherSource);
        if(!sendReport(w,initial.selector)) return 7;
    } else if(controlPort) {
        w.control.report("28964 control");
        w.trial.report("3074 trial");
    } else {
        printf("T5 context recvfrom/recvmsg: 16B=%u other_sizes=%u unattributed=%u udp=%u indicated=%u dropped=%u. Zero is inconclusive.\n",
               w.trial.session.load(),w.trial.settings.load()+w.trial.other.load(),w.trial.unattributed.load(),
               w.trial.udp.load(),w.trial.indicated.load(),w.trial.dropped.load());
    }
    return 0;
}
}

int wmain(int argc,wchar_t** argv) {
    unsigned long port=0, controlPort=0;
    ULONG local=0,guest=0;
    const bool invite=argc==5 && !wcscmp(argv[1],L"--invite");
    const bool consoleTrial=argc==3 && !wcscmp(argv[1],L"--console-relay");
    const bool connectedControl=consoleTrial || (argc==3 && !wcscmp(argv[1],L"--local"));
    if(connectedControl || invite || (argc==3 && !wcscmp(argv[1],L"--watch")) || (argc==4 && !wcscmp(argv[1],L"--pair"))) {
        if(invite && (InetPtonW(AF_INET,argv[3],&local)!=1 || InetPtonW(AF_INET,argv[4],&guest)!=1 ||
                      !privatePair(local,guest))) return 1;
        for(int i=2;i<(invite?3:argc);++i) {
            wchar_t* end=nullptr;
            auto n=wcstoul(argv[i],&end,10);
            if(*end || n<1024 || n>65535 || n==3074 || n==28964 || n==28960 || n==port) return 1;
            if(i==2) port=n; else controlPort=n;
        }
    } else if(argc!=2 || wcscmp(argv[1],L"--calibrate")) {
        puts("Use --calibrate, --watch <source>, --pair <trial> <control>, --local <source>, --console-relay <source> or --invite <guard> <host> <guest>"); return 1;
    }
    WSADATA data{};
    if(WSAStartup(MAKEWORD(2,2),&data)) return 1;
    if(!SetConsoleCtrlHandler(interrupt,TRUE)) { WSACleanup();return 1; }
    int status=observe(htons(static_cast<USHORT>(port)),htons(static_cast<USHORT>(controlPort)),local,guest,connectedControl,consoleTrial);
    finished=true;
    SetConsoleCtrlHandler(interrupt,FALSE);
    WSACleanup();
    return status;
}
