import struct, sys
from pathlib import Path
p=Path(sys.argv[1]); b=p.read_bytes(); print(p.name,'len',len(b))
magic,ver,cnt,flags=struct.unpack_from('<IHHQ',b,0); print('hdr',hex(magic),ver,cnt,hex(flags))
# material entry size for v32 = 100
off=16
for i in range(min(cnt,3)):
    matNameOffset,matNameHash,propBlockSize,propCount,texCount,gpbfN,gpbfP,bake,shaderType,flagsA,flagsB,shaderLOD,propHeadersOffset,texHeadersOffset,gpubOffset,propDataOffset,mmtrPathOffset,mmtrsDataOffset=struct.unpack_from('<QIiiiIIiiiiiQQQQQQ',b,off)
    print('MAT',i,'entry',off,'nameOff',matNameOffset,'hash',hex(matNameHash),'propBlock',propBlockSize,'props',propCount,'tex',texCount,'shader',shaderType,'propHeaderOff',propHeadersOffset,'texHeaderOff',texHeadersOffset,'propDataOff',propDataOffset,'mmtrOff',mmtrPathOffset)
    # read name
    if matNameOffset<len(b):
        end=matNameOffset
        while end+1<len(b) and b[end:end+2]!=b'\0\0': end+=2
        print('  name',b[matNameOffset:end].decode('utf-16le','replace'),'mmtr',b[mmtrPathOffset:matNameOffset].decode('utf-16le','replace')[:100])
    print('  prop headers:')
    for j in range(min(propCount,6)):
        po=propHeadersOffset+24*j
        if po+24>len(b): print('   prop',j,'OUT OF FILE',po); break
        nameOff,uh,ah,dataOff,paramCount,flag=struct.unpack_from('<QIIiHH',b,po)
        absval=propDataOffset+dataOff
        print('   prop',j,'nameOff',nameOff,'dataOff(rel)',dataOff,'abs',absval,'params',paramCount,'end',absval+4*paramCount)
    off+=100
