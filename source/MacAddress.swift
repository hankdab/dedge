import Foundation
import Darwin

/// A snapshot of active interfaces. This never resolves a name, opens a socket, or probes a peer.
struct LocalIPv4: Hashable {
    let ip:String
    let prefix:Int
    static func number(_ ip:String)->UInt32? {
        let fields=ip.split(separator:".",omittingEmptySubsequences:false)
        guard fields.count==4 else {return nil}
        var result:UInt32=0
        for part in fields {
            guard let v=UInt8(part),String(v)==part else {return nil}
            result=(result<<8)|UInt32(v)
        }
        return result
    }
    static func allowed(_ ip:String)->Bool {
        guard let n=number(ip) else {return false}
        return n>>24==10 || n>>20==0xac1 || n>>16==0xc0a8
    }
    static func candidates(_ input:[LocalIPv4])->[LocalIPv4] {
        Array(Set(input.filter{ (1...32).contains($0.prefix) && allowed($0.ip) })).sorted {
            $0.ip == $1.ip ? $0.prefix>$1.prefix : $0.ip<$1.ip
        }
    }
    static func choose(_ input:[LocalIPv4],peer:String)->String? {
        let available=candidates(input)
        guard !available.contains(where:{$0.ip==peer}) else {return nil}
        if let first=available.first,available.allSatisfy({$0.ip==first.ip}) {return first.ip}
        guard allowed(peer),let n=number(peer) else {return nil}
        let onLink=available.filter {
            let mask=UInt32.max<<(32-$0.prefix)
            return (number($0.ip)! & mask)==(n & mask)
        }
        guard let longest=onLink.map(\.prefix).max() else {return nil}
        let matches=Set(onLink.filter{$0.prefix==longest}.map(\.ip))
        return matches.count==1 ? matches.first : nil
    }
    /// A subnet mismatch is a hint, not proof that a routed peer is unreachable.
    static func hint(_ input:[LocalIPv4],local:String,peer:String)->String? {
        guard allowed(peer),let remote=number(peer) else {return nil}
        let links=candidates(input)
        if local==peer || links.contains(where:{$0.ip==peer}) {
            return "Windows 地址与本机重复，请核对对端地址。"
        }
        if links.isEmpty {return "未识别到可用网卡。检查网络或手动填写本机地址。"}
        let selected=links.filter{local.isEmpty || $0.ip==local}
        if selected.isEmpty {
            return allowed(local) ? "所填地址不在当前网卡列表中。可点「自动识别」更新。" : nil
        }
        let match=selected.contains { link in
            let mask=UInt32.max<<(32-link.prefix)
            return (number(link.ip)! & mask)==(remote & mask)
        }
        return match ? nil : "两端地址不在同一网段。换网后请核对 Windows 地址，配对设置已保留。"
    }
    static func interfaces()->[LocalIPv4] {
        var head:UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head)==0,let start=head else {return []}
        defer {freeifaddrs(start)}
        var found=[LocalIPv4]()
        let required=UInt32(IFF_UP|IFF_RUNNING|IFF_BROADCAST)
        for p in sequence(first:start,next:{$0.pointee.ifa_next}) {
            let link=p.pointee
            guard link.ifa_flags & required == required,
                  link.ifa_flags & UInt32(IFF_LOOPBACK|IFF_POINTOPOINT)==0,
                  let address=link.ifa_addr,let netmask=link.ifa_netmask,
                  address.pointee.sa_family==AF_INET,
                  let rawName=link.ifa_name else {continue}
            let name=String(cString:rawName)
            guard ["en","bond","vlan"].contains(where:{name.hasPrefix($0)}) else {continue}
            func value(_ ptr:UnsafeMutablePointer<sockaddr>)->UInt32 {
                ptr.withMemoryRebound(to:sockaddr_in.self,capacity:1) {UInt32(bigEndian:$0.pointee.sin_addr.s_addr)}
            }
            let n=value(address),mask=value(netmask),bits=mask.nonzeroBitCount
            guard bits>0,mask==UInt32.max<<(32-bits) else {continue}
            let ip=[24,16,8,0].map{String((n>>$0)&255)}.joined(separator:".")
            found.append(LocalIPv4(ip:ip,prefix:bits))
        }
        return candidates(found)
    }
}
