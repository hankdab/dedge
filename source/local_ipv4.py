"""Local adapters only. No sockets, DNS, LAN probes or access to stored credentials."""
import ctypes as C
from ctypes import wintypes as W
import ipaddress
from bridge import office_ip


def candidates(pairs):
    result=set()
    for ip,prefix in pairs:
        try:
            if type(ip) is str and type(prefix) is int and 1<=prefix<=32:
                result.add((office_ip(ip),prefix))
        except ValueError:
            pass
    return sorted(result)


def choose(pairs,peer):
    available=candidates(pairs)
    unique={ip for ip,_ in available}
    if peer in unique:
        return None
    if len(unique)==1:
        return next(iter(unique))
    try:
        remote=ipaddress.IPv4Address(office_ip(peer))
    except (TypeError,ValueError):
        return None
    matches=[(prefix,ip) for ip,prefix in available
             if remote in ipaddress.IPv4Network((ip,prefix),strict=False)]
    if not matches:
        return None
    longest=max(prefix for prefix,_ in matches)
    best={ip for prefix,ip in matches if prefix==longest}
    return next(iter(best)) if len(best)==1 else None


def hint(pairs,local,peer):
    """Use only local prefixes. A routed peer may be reachable despite the hint."""
    try:
        remote=ipaddress.IPv4Address(office_ip(peer))
    except (TypeError,ValueError):
        return None
    links=candidates(pairs)
    if local==peer or any(ip==peer for ip,_ in links):
        return "Mac 地址与本机重复，请核对对端地址。"
    if not links:
        return "未识别到可用网卡。检查网络或手动填写本机地址。"
    selected=[pair for pair in links if not local or pair[0]==local]
    if not selected:
        try:
            office_ip(local)
        except (TypeError,ValueError):
            return None
        return "所填地址不在当前网卡列表中。可点「自动识别」更新。"
    if not any(remote in ipaddress.IPv4Network(pair,strict=False) for pair in selected):
        return "两端地址不在同一网段。换网后请核对 Mac 地址，配对设置已保留。"
    return None


class SocketAddress(C.Structure):
    _fields_=[("address",C.c_void_p),("length",C.c_int)]


class Unicast(C.Structure):
    pass


Unicast._fields_=[("alignment",C.c_uint64),("next",C.POINTER(Unicast)),
                  ("address",SocketAddress),("prefix_origin",C.c_int),("suffix_origin",C.c_int),
                  ("dad",C.c_int),("valid",C.c_uint32),("preferred",C.c_uint32),
                  ("lease",C.c_uint32),("prefix",C.c_ubyte)]


class Adapter(C.Structure):
    pass


Adapter._fields_=[("alignment",C.c_uint64),("next",C.POINTER(Adapter)),("name",C.c_char_p),
                  ("unicast",C.POINTER(Unicast)),("anycast",C.c_void_p),("multicast",C.c_void_p),
                  ("dns",C.c_void_p),("suffix",C.c_wchar_p),("description",C.c_wchar_p),
                  ("friendly",C.c_wchar_p),("physical",C.c_ubyte*8),("length",C.c_uint32),
                  ("flags",C.c_uint32),("mtu",C.c_uint32),("kind",C.c_uint32),("status",C.c_int)]


def extract(node):
    result=[]
    while node:
        adapter=node.contents
        node=adapter.next
        if adapter.status!=1 or adapter.kind not in (6,71):  # operational Ethernet / Wi-Fi
            continue
        label=((adapter.friendly or "")+" "+(adapter.description or "")).lower()
        if any(s in label for s in ("vethernet","hyper-v","vmware","virtualbox","tap-windows","vpn","tunnel","loopback")):
            continue
        item=adapter.unicast
        while item:
            data=item.contents
            item=data.next
            if data.dad!=4 or not data.address.address or data.address.length<16:
                continue
            raw=C.string_at(data.address.address,8)
            if raw[:2]==b"\x02\x00":
                result.append((str(ipaddress.IPv4Address(raw[4:8])),data.prefix))
    return candidates(result)


def interfaces():
    try:
        get=C.WinDLL("iphlpapi").GetAdaptersAddresses
        get.restype=W.ULONG
        get.argtypes=[W.ULONG,W.ULONG,C.c_void_p,C.POINTER(Adapter),C.POINTER(W.ULONG)]
        size=W.ULONG(15360)
        for _ in range(3):
            if not 0<size.value<=4*1024*1024:
                break
            buf=C.create_string_buffer(size.value)
            node=C.cast(buf,C.POINTER(Adapter))
            code=get(2,0x0e,None,node,C.byref(size))
            if code==0:
                return extract(node)
            if code!=111:  # ERROR_BUFFER_OVERFLOW
                break
    except (OSError,AttributeError):
        pass
    return []
