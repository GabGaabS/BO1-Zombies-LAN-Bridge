// Offline Windows SDK test. Exercise the real callback without starting ETW.
#define wmain observer_main
#include "../../tools/lan_bridge/receive_observer.cpp"
#undef wmain
#include <cassert>

int main() {
    Watch w;
    w.process=GetCurrentProcessId()+1;
    w.port=htons(51000);
    w.controlPort=htons(51001);
    unsigned char bytes[96]{};
    EVENT_RECORD ev{};
    ev.UserContext=&w;
    ev.UserData=bytes;
    auto& h=ev.EventHeader;
    h.ProviderId=network;
    h.EventDescriptor.Id=udpReceiveEvent;
    auto put=[&](size_t pos, auto value){ memcpy(bytes+pos,&value,sizeof value); };
    put(8,loopback); put(12,loopback); put(18,w.port);
    put(16,htons(28964));
    ev.UserDataLength=28;
    receive(&ev);
    assert(!w.trial.udp && !w.control.udp);
    put(16,htons(3074));
    receive(&ev);
    assert(w.trial.udp==1);
    ev.UserDataLength=19;
    receive(&ev);
    assert(w.trial.udp==1);

    h.ProviderId=afd;
    for(unsigned width : {4,8}) {
        h.Flags=width==4?EVENT_HEADER_FLAG_32_BIT_HEADER:EVENT_HEADER_FLAG_64_BIT_HEADER;
        auto event=[&](USHORT id, USHORT src, DWORD n) {
            memset(bytes,0,sizeof bytes);
            h.EventDescriptor.Id=id;
            bool read=id==1009 || id==1015;
            size_t pos=read?(width==4?24:36):(width==4?20:32);
            put(0,DWORD(1));
            put(pos,n);
            pos+=read?8:4;
            put(pos,DWORD(16));
            put(pos+4,USHORT(AF_INET)); put(pos+6,src); put(pos+8,loopback);
            ev.UserDataLength=static_cast<USHORT>(pos+20+(id==1033?4:0));
        };
        h.ProcessId=w.process;
        event(1009,w.controlPort,14); receive(&ev);
        event(1015,w.port,16); receive(&ev);
        --ev.UserDataLength; receive(&ev);
        event(1009,htons(51002),16); receive(&ev);
        event(1009,w.port,16);
        put(0,DWORD(0)); receive(&ev);
        put(0,DWORD(1)); put(width==4?28:40,DWORD(1)); receive(&ev);
        h.ProcessId=0;
        event(1009,w.port,16); receive(&ev);
        event(3004,w.port,16); receive(&ev);
        event(1033,w.controlPort,14); receive(&ev);
    }
    assert(w.control.settings==2 && !w.control.session && w.control.dropped==2);
    assert(w.trial.session==2 && !w.trial.settings && w.trial.unattributed==2);
    assert(w.trial.indicated==2 && !w.trial.dropped && !w.control.indicated);
    Watch pc;
    pc.process=GetCurrentProcessId()+1;
    pc.local=htonl(0xc0a81617); pc.guest=htonl(0xc0a81663);
    assert(privatePair(pc.local,pc.guest));
    assert(!privatePair(pc.local,pc.local) && !privatePair(pc.local,loopback));
    assert(!privatePair(pc.local,htonl(0xc0a81763)) && !privatePair(pc.local,htonl(0xc0a816ff)));
    ev.UserContext=&pc;
    h.ProviderId=network; h.EventDescriptor.Id=43;
    ev.UserDataLength=28;
    put(8,pc.local); put(12,pc.guest); put(16,htons(3074)); put(18,htons(3074));
    receive(&ev);
    put(16,htons(28960)); receive(&ev);
    put(16,htons(3074)); put(18,htons(28960)); receive(&ev);
    put(12,htonl(0xc0a81611)); put(18,htons(3074)); receive(&ev);
    assert(pc.trial.udp==1 && pc.otherDestination==1 && pc.otherSource==1);
    Watch local;
    local.connectedControl=true;
    local.port=htons(51000);
    assert(local.source(loopback,local.port,htons(3074))==&local.trial);
    assert(!local.source(loopback,local.port,htons(28964)));
    assert(!local.source(pc.guest,local.port,htons(3074)));
    assert(!local.source(loopback,htons(51001),htons(3074)));
    h.ProviderId=afd; h.ProcessId=pc.process;
    h.Flags=EVENT_HEADER_FLAG_64_BIT_HEADER;
    h.EventDescriptor.Id=3004;
    memset(bytes,0,sizeof bytes);
    ev.UserDataLength=56;
    put(16,ULONGLONG(10)); put(32,DWORD(16)); put(36,DWORD(16));
    put(40,USHORT(AF_INET)); put(42,htons(3074)); put(44,pc.guest);
    receive(&ev);
    assert(pc.trial.indicated==1 && pc.trial.endpoint.token==10);
    h.EventDescriptor.Id=1006;
    ev.UserDataLength=44;
    put(36,DWORD(16)); put(40,DWORD(0)); receive(&ev);
    put(0,DWORD(1)); receive(&ev);
    put(16,ULONGLONG(11)); receive(&ev);
    put(16,ULONGLONG(10)); h.ProcessId=0; receive(&ev);
    assert(pc.trial.endpoint.attempts==1 && pc.trial.endpoint.completed==1);
    assert(pc.trial.endpoint.size16==1 && !pc.trial.session);
    pc.trial.endpoint.note(11);
    assert(pc.trial.endpoint.ambiguous);
    // Verify the exact shared report format read by observe_invitation.py.
    pc.port=htons(51000);
    wchar_t name[96];
    swprintf_s(name,L"Local\\BO1-Report-%lu-51000",GetCurrentProcessId());
    HANDLE mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,60,name);
    assert(mapping && GetLastError()!=ERROR_ALREADY_EXISTS);
    void* view=MapViewOfFile(mapping,FILE_MAP_READ,0,0,60);
    assert(view && sendReport(pc,GetCurrentProcessId()));
    const DWORD expected[]={1,1,1,0,0,0,1,1,0,1,1,1,1,1,0};
    assert(!memcmp(view,expected,sizeof expected));
    UnmapViewOfFile(view);
    CloseHandle(mapping);
    puts("PASS: UDP tuple, AFD 32/64, dropped, read completion, wrong source and short records");
}
