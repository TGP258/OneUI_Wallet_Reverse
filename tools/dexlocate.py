import sys, struct

def uleb(data, off):
    result = 0; shift = 0
    while True:
        b = data[off]; off += 1
        result |= (b & 0x7f) << shift
        if b < 0x80: break
        shift += 7
    return result, off

def sleb(data, off):
    result = 0; shift = 0
    while True:
        b = data[off]; off += 1
        result |= (b & 0x7f) << shift
        shift += 7
        if b < 0x80: break
    if result & (1 << (shift-1)):
        result -= 1 << shift
    return result, off

class Dex:
    def __init__(self, path):
        self.path = path
        self.data = open(path,'rb').read()
        d = self.data
        hdr = lambda o: struct.unpack_from('<I', d, o)[0]
        self.string_ids_size, self.string_ids_off = hdr(0x38), hdr(0x3c)
        self.type_ids_size, self.type_ids_off = hdr(0x40), hdr(0x44)
        self.proto_ids_size, self.proto_ids_off = hdr(0x48), hdr(0x4c)
        self.method_ids_size, self.method_ids_off = hdr(0x58), hdr(0x5c)
        self.class_defs_size, self.class_defs_off = hdr(0x60), hdr(0x64)
        self.sid_cache = {}
    def string(self, idx):
        if idx in self.sid_cache: return self.sid_cache[idx]
        off = struct.unpack_from('<I', self.data, self.string_ids_off + idx*4)[0]
        # MUTF-8: uleb length then bytes
        n, p = uleb(self.data, off)
        raw = self.data[p:p+n]
        s = raw.decode('utf-8','replace')
        self.sid_cache[idx] = s
        return s
    def string_idx(self, target):
        for i in range(self.string_ids_size):
            if self.string(i) == target:
                return i
        return -1
    def type_name(self, tidx):
        # type_id_item -> descriptor_idx (a string_id index) -> string_data
        sidx_id = struct.unpack_from('<I', self.data, self.type_ids_off + tidx*4)[0]
        soff = struct.unpack_from('<I', self.data, self.string_ids_off + sidx_id*4)[0]
        n, p = uleb(self.data, soff)
        return self.data[p:p+n].decode('utf-8','replace')
    def methods(self):
        """yield (method_idx, class_name, method_name, descriptor, code_off)"""
        d = self.data
        # class_def -> class_data
        cls_of = {}
        for ci in range(self.class_defs_size):
            base = self.class_defs_off + ci*32
            class_idx = struct.unpack_from('<I', d, base)[0]
            class_data_off = struct.unpack_from('<I', d, base+24)[0]
            cname = self.type_name(class_idx)
            if class_data_off == 0: continue
            off = class_data_off
            sf, off = uleb(d, off); iff, off = uleb(d, off)
            dm, off = uleb(d, off); vm, off = uleb(d, off)
            def skip_fields(o, count):
                idx = 0
                for _ in range(count):
                    diff, o = uleb(d, o); idx += diff
                    _, o = uleb(d, o)
                return o
            off = skip_fields(off, sf); off = skip_fields(off, iff)
            midx = 0
            for _ in range(dm+vm):
                diff, off = uleb(d, off); midx += diff
                acc, off = uleb(d, off); code_off, off = uleb(d, off)
                cls_of[midx] = (cname, code_off)
        for midx in range(self.method_ids_size):
            base = self.method_ids_off + midx*8
            class_idx, proto_idx, name_idx = struct.unpack_from('<HHI', d, base)
            cname, code_off = cls_of.get(midx, (self.type_name(class_idx), 0))
            mname = self.string(name_idx)
            # proto
            pbase = self.proto_ids_off + proto_idx*12
            shorty_idx, ret_idx, params_off = struct.unpack_from('<II I', d, pbase)
            params = []
            if params_off:
                p = params_off
                n = struct.unpack_from('<I', d, p)[0]; p += 4
                for _ in range(n):
                    t = struct.unpack_from('<H', d, p)[0]; p += 2
                    params.append(self.type_name(t))
            rett = self.type_name(ret_idx)
            desc = '('+''.join(params)+')'+rett
            yield midx, cname, mname, desc, code_off
    def dump_code(self, code_off, sidxs):
        """Scan code units; collect target string hits plus nearby int constants (apiCodes)."""
        d = self.data
        if code_off == 0: return set(), []
        insns_size = struct.unpack_from('<I', d, code_off+12)[0]
        insns_off = code_off + 16
        found = set(); ints = []
        end = insns_off + insns_size*2
        p = insns_off
        while p + 4 <= end:
            op = d[p]
            if op == 0x1a:  # const-string vAA, string@BBBB
                sidx = struct.unpack_from('<H', d, p+2)[0]
                if sidx in sidxs: found.add(sidx)
                p += 4; continue
            if op == 0x1b:  # const-string/jumbo
                sidx = struct.unpack_from('<I', d, p+2)[0]
                if sidx in sidxs: found.add(sidx)
                p += 6; continue
            # const/4 vAA, #+BB (0x12), const/16 vAA, #+BBBB (0x13),
            # const vAA, #+BBBBBBBB (0x14), const/high16 (0x15)
            if op == 0x12:
                val = struct.unpack_from('<b', d, p+2)[0]; ints.append((p-insns_off, val)); p += 2; continue
            if op == 0x13:
                val = struct.unpack_from('<h', d, p+2)[0]; ints.append((p-insns_off, val)); p += 4; continue
            if op == 0x14:
                val = struct.unpack_from('<i', d, p+2)[0]; ints.append((p-insns_off, val)); p += 6; continue
            if op == 0x15:
                val = struct.unpack_from('<h', d, p+2)[0] << 16; ints.append((p-insns_off, val)); p += 4; continue
            p += 2
        return found, ints

def main():
    targets = [
        'payment/v1.0/pmt/transit/deletecard',
        'shpmt/v1/nfcos/biz/cancelorder',
        'transcardcmn/v1/c2s/order/cancel',
        'payment/v1.0/pmt/transit/cancelorder',
        'shpmt/v1/nfcos/biz/getunfinishedorder',
        'payment/v1.0/pmt/transit/getunfinishedorder',
        'payment/v1.0/pmt/transit/orderrefundapply',
        'payment/v1.0/pmt/transit/getorderlist',
    ]
    import glob
    files = sorted(glob.glob('.device-analysis/spay-dex/classes*.dex'))
    for f in files:
        dex = Dex(f)
        idxmap = {}
        for t in targets:
            i = dex.string_idx(t)
            if i >= 0: idxmap[i] = t
        if not idxmap: continue
        sidxs = set(idxmap)
        print('==== %s ====' % f)
        for midx, cname, mname, desc, code_off in dex.methods():
            refs, ints = dex.dump_code(code_off, sidxs)
            if not refs: continue
            for r in refs:
                print('  [%s]' % idxmap[r])
                print('    %s -> %s%s  (code_off=0x%x)' % (cname, mname, desc, code_off))
                # constants in 4000-4999 range are likely apiCodes
                api = [v for _, v in ints if 1000 <= v <= 99999]
                print('    ints:', sorted(set(api)))

main()
