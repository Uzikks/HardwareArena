"""Windows hardware inventory extension; never export PnP instance identifiers."""
import ctypes, re
from collections import Counter

PS_EXTRA = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$issues = @()
function Decode($a) { -join @($a | Where-Object { $_ -gt 0 } | ForEach-Object { [char]$_ }) }
$monitors = @()
try {
 $monitors = @(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorID | Where-Object Active | ForEach-Object {
  [pscustomobject]@{ Manufacturer = (Decode $_.ManufacturerName); Model = (Decode $_.UserFriendlyName); ProductCode = (Decode $_.ProductCodeID); HardwareCode = (($_.InstanceName -split '\\')[1]); Source = 'EDID' }
 })
} catch { $issues += 'EDID indisponivel' }
$devices = @()
$classes = @('Mouse','Keyboard','HIDClass','AudioEndpoint','MEDIA','Camera','Image','Bluetooth','Net','USB','USBDevice','GameController','Printer','Ports')
$all = @()
try {
 $all = @(Get-CimInstance -ClassName Win32_PnPEntity -ErrorAction Stop | Where-Object { $_.Present -ne $false -and $_.ConfigManagerErrorCode -eq 0 -and $_.PNPClass -in $classes } | ForEach-Object {
  [pscustomobject]@{ Class=$_.PNPClass; Name=$_.Name; Manufacturer=$_.Manufacturer; Id=$_.PNPDeviceID; Source='CIM PnP' }
 })
} catch { $issues += 'CIM PnP falhou; tentando alternativa.' }
if ($all.Count -eq 0) {
 try {
  $all = @(Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object { $_.Class -in $classes } | ForEach-Object {
   [pscustomobject]@{ Class=$_.Class; Name=$_.FriendlyName; Manufacturer=''; Id=$_.InstanceId; Source='Get-PnpDevice' }
  })
 } catch { $issues += 'Get-PnpDevice indisponivel.' }
}
# Query input devices independently: one failing class must not erase all devices.
foreach ($entry in @(@{Class='Mouse'; Cim='Win32_PointingDevice'},@{Class='Keyboard'; Cim='Win32_Keyboard'},@{Class='MEDIA'; Cim='Win32_SoundDevice'})) {
 try {
  $all += @(Get-CimInstance -ClassName $entry.Cim -ErrorAction Stop | ForEach-Object {
   [pscustomobject]@{ Class=$entry.Class; Name=$_.Name; Manufacturer=$_.Manufacturer; Id=$_.PNPDeviceID; Source=$entry.Cim }
  })
 } catch { $issues += ('Consulta parcial: '+$entry.Class) }
}
$busNames = @{}
$containers = @{}
$parents = @{}
$localGroups = @{}
$usbIds = @($all | Where-Object { $_.Id -match '^(USB|HID)\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}|^BTH(ENUM|LEDEVICE)\\' } | ForEach-Object {$_.Id} | Sort-Object -Unique)
if ($usbIds.Count -gt 0 -and (Get-Command Get-PnpDeviceProperty -ErrorAction SilentlyContinue)) {
 try {
  Get-PnpDeviceProperty -InstanceId $usbIds -KeyName 'DEVPKEY_Device_BusReportedDeviceDesc' -ErrorAction SilentlyContinue | ForEach-Object { if ($_.Data -and $_.InstanceId) { $busNames[[string]$_.InstanceId] = [string]$_.Data } }
 } catch { $issues += 'Descricoes USB parciais.' }
 foreach ($propertyKey in @('DEVPKEY_Device_ContainerId','DEVPKEY_Device_Parent')) {
  try {
   Get-PnpDeviceProperty -InstanceId $usbIds -KeyName $propertyKey -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Data -and $_.InstanceId) {
     if ($propertyKey -eq 'DEVPKEY_Device_ContainerId') { $containers[[string]$_.InstanceId] = [string]$_.Data }
     else { $parents[[string]$_.InstanceId] = [string]$_.Data }
    }
   }
  } catch { $issues += 'Agrupamento fisico parcial.' }
 }
}
foreach ($device in $all) {
 try {
  $deviceId = [string]$device.Id
  $vendorCode = ''; $productCode = ''; $bus = ''
  if ($deviceId -match 'VID_([0-9A-F]{4})&PID_([0-9A-F]{4})') { $vendorCode=$Matches[1]; $productCode=$Matches[2] }
  if ($deviceId -and $busNames.ContainsKey($deviceId)) { $bus=$busNames[$deviceId] }
  # Read only the friendly description, never export the instance path.
  if (!$bus -and $deviceId -match '^(USB|HID)\\') {
   try { $bus = [string](Get-ItemPropertyValue -LiteralPath ('HKLM:\SYSTEM\CurrentControlSet\Enum\'+$deviceId) -Name 'FriendlyName' -ErrorAction Stop) } catch {}
  }
  # Replace local identifiers with temporary, non-persistent group labels.
  $physicalKey = ''; $groupLabel = ''; $groupSource = ''
  if ($deviceId -and $containers.ContainsKey($deviceId)) {
   $candidate = $containers[$deviceId].Trim('{}')
   if ($candidate -and $candidate -ne '00000000-0000-0000-0000-000000000000' -and $candidate -ne '00000000-0000-0000-ffff-ffffffffffff') { $physicalKey='container:'+$candidate; $groupSource='container' }
  }
  if (!$physicalKey -and $deviceId -and $vendorCode -and $productCode) {
   $ancestor=$deviceId; $usbPrefix='^USB\\VID_'+$vendorCode+'&PID_'+$productCode+'\\'
   for ($step=0; $step -lt 8; $step++) {
    if ($ancestor -match $usbPrefix) { $physicalKey='usb:'+$ancestor; $groupSource='usb_parent'; break }
    if (!$parents.ContainsKey($ancestor)) { break }
    $ancestor=$parents[$ancestor]
   }
  }
  if ($physicalKey) {
   if (!$localGroups.ContainsKey($physicalKey)) { $localGroups[$physicalKey]='device-'+($localGroups.Count+1) }
   $groupLabel=$localGroups[$physicalKey]
  }
  $devices += [pscustomobject]@{ Group=$groupLabel; GroupSource=$groupSource; Class=$device.Class; Name=$device.Name; Manufacturer=$device.Manufacturer; VID=$vendorCode; PID=$productCode; BusName=$bus; Source=$device.Source }
 } catch { continue }
}
if ($devices.Count -eq 0) { $issues += 'Nenhum dispositivo PnP identificado.' }
[ordered]@{ monitors=@($monitors); devices=@($devices); issues=@($issues) } | ConvertTo-Json -Depth 5 -Compress
'''

# Generic driver strings are not product brands. VID is manufacturer of USB interface,
# which may be an OEM, not the retail brand.
VID = {'1532':'Razer','046D':'Logitech','1B1C':'Corsair','1038':'SteelSeries','0951':'Kingston','0B05':'ASUS','1462':'MSI','1458':'Gigabyte','04D9':'Holtek (OEM)','258A':'Sino Wealth (OEM)','045E':'Microsoft','054C':'Sony','057E':'Nintendo','28DE':'Valve','2516':'Cooler Master','041E':'Creative','1395':'Sennheiser','0D8C':'C-Media (OEM)','0BDA':'Realtek','05AC':'Apple','2DC8':'8BitDo'}
EDID = {'TCL':'TCL','AUS':'ASUS','ACR':'Acer','BNQ':'BenQ','DEL':'Dell','SAM':'Samsung','GSM':'LG','HWP':'HP','PHL':'Philips','AOC':'AOC','MSI':'MSI','VSC':'ViewSonic','LEN':'Lenovo','SNY':'Sony','BOE':'BOE','AUO':'AU Optronics','GBT':'Gigabyte'}
CATEGORIES = ('Mouse','Teclado','Monitor','Headset / fone','Caixas de som','Microfone','Webcam','Controle','Mousepad','Fonte','Gabinete','Cooler / water cooler','Outros')
CLASS = {'mouse':'Mouse','keyboard':'Teclado','hidclass':'HID / controles','gamecontroller':'Controle','audioendpoint':'Áudio','media':'Áudio / multimídia','camera':'Webcam','image':'Imagem / webcam','bluetooth':'Bluetooth','net':'Rede','usb':'USB','usbdevice':'USB','printer':'Impressora','ports':'Portas'}
GENERIC = re.compile(r'(^\s*$|hid.compliant|hid.compat[ií]vel|dispositivo de interface humana|usb input device|dispositivo de entrada usb|usb composite device|dispositivo usb composto|generic (usb|pnp|hub)|hub usb|usb root hub|usb.*host controller|standard ps/2|teclado padr[aã]o|mouse compat[ií]vel|hid keyboard device|dispositivo de teclado hid|dispositivo de mouse hid|mouse compatible|consumer control|controle de consumidor|vendor.defined|definido pelo fornecedor|system controller)', re.I)

def text(v): return str(v or '').strip()

def display_modes():
    """Active desktop modes via Win32 GDI. Match EDID internally, export only product code."""
    from ctypes import wintypes as w
    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_=[('cb',w.DWORD),('DeviceName',w.WCHAR*32),('DeviceString',w.WCHAR*128),('StateFlags',w.DWORD),('DeviceID',w.WCHAR*128),('DeviceKey',w.WCHAR*128)]
    # DEVMODEW layout: the printer/display union occupies 16 bytes.
    class DEVMODE(ctypes.Structure):
        _fields_=[('dmDeviceName',w.WCHAR*32),('dmSpecVersion',w.WORD),('dmDriverVersion',w.WORD),('dmSize',w.WORD),('dmDriverExtra',w.WORD),('dmFields',w.DWORD),('union',ctypes.c_byte*16),('dmColor',ctypes.c_short),('dmDuplex',ctypes.c_short),('dmYResolution',ctypes.c_short),('dmTTOption',ctypes.c_short),('dmCollate',ctypes.c_short),('dmFormName',w.WCHAR*32),('dmLogPixels',w.WORD),('dmBitsPerPel',w.DWORD),('dmPelsWidth',w.DWORD),('dmPelsHeight',w.DWORD),('dmDisplayFlags',w.DWORD),('dmDisplayFrequency',w.DWORD),('dmICMMethod',w.DWORD),('dmICMIntent',w.DWORD),('dmMediaType',w.DWORD),('dmDitherType',w.DWORD),('dmReserved1',w.DWORD),('dmReserved2',w.DWORD),('dmPanningWidth',w.DWORD),('dmPanningHeight',w.DWORD)]
    u=ctypes.WinDLL('user32'); enum=u.EnumDisplayDevicesW; enum.argtypes=[w.LPCWSTR,w.DWORD,ctypes.POINTER(DISPLAY_DEVICE),w.DWORD]; enum.restype=w.BOOL
    mode=u.EnumDisplaySettingsW; mode.argtypes=[w.LPCWSTR,w.DWORD,ctypes.POINTER(DEVMODE)]; mode.restype=w.BOOL
    out=[]
    for i in range(64):
        d=DISPLAY_DEVICE(); d.cb=ctypes.sizeof(d)
        if not enum(None,i,ctypes.byref(d),0): break
        if not d.StateFlags & 1 or d.StateFlags & 8: continue
        m=DEVMODE(); m.dmSize=ctypes.sizeof(m)
        if not mode(d.DeviceName,0xffffffff,ctypes.byref(m)): continue
        targets=[]
        for j in range(32):
            target=DISPLAY_DEVICE(); target.cb=ctypes.sizeof(target)
            if not enum(d.DeviceName,j,ctypes.byref(target),0): break
            if not target.StateFlags & 1: continue
            match=re.match(r'(?:MONITOR|DISPLAY)\\([A-Z0-9]+)\\',target.DeviceID,re.I)
            targets.append({'code':match.group(1).upper() if match else '', 'name':target.DeviceString})
        out.append({'display':f'Tela {len(out)+1}','width':int(m.dmPelsWidth),'height':int(m.dmPelsHeight),'hz':int(m.dmDisplayFrequency) if m.dmDisplayFrequency>1 else None,'primary':bool(d.StateFlags&4),'targets':targets})
    return out

def raw_input_devices():
    """Independent Win32 enumeration of attached input interfaces; no input recording."""
    from ctypes import wintypes as w
    class ITEM(ctypes.Structure):
        _fields_=[('handle',w.HANDLE),('type',w.DWORD)]
    u=ctypes.WinDLL('user32',use_last_error=True)
    enum=u.GetRawInputDeviceList; enum.argtypes=[ctypes.POINTER(ITEM),ctypes.POINTER(w.UINT),w.UINT]; enum.restype=w.UINT
    info=u.GetRawInputDeviceInfoW; info.argtypes=[w.HANDLE,w.UINT,ctypes.c_void_p,ctypes.POINTER(w.UINT)]; info.restype=w.UINT
    error=0xffffffff; count=w.UINT()
    if enum(None,ctypes.byref(count),ctypes.sizeof(ITEM))==error: raise OSError('Raw Input enumeration')
    if not count.value or count.value>4096: return []
    items=(ITEM*count.value)(); n=enum(items,ctypes.byref(count),ctypes.sizeof(ITEM))
    if n==error: raise OSError('Raw Input device list changed')
    rows=[]
    for item in items[:n]:
        if item.type not in (0,1): continue
        size=w.UINT()
        if info(item.handle,0x20000007,None,ctypes.byref(size))==error or not 0<size.value<32768: continue
        buf=ctypes.create_unicode_buffer(size.value+1)
        if info(item.handle,0x20000007,buf,ctypes.byref(size))==error: continue
        match=re.search(r'VID_([0-9A-F]{4})&PID_([0-9A-F]{4})',buf.value,re.I)
        vid,pid=match.groups() if match else ('','')
        cat='Mouse' if item.type==0 else 'Keyboard'
        rows.append({'Class':cat,'Name':'Mouse compatível com HID' if item.type==0 else 'Dispositivo de teclado HID','VID':vid,'PID':pid,'Source':'Win32 Raw Input'})
    return rows

def normalize(raw, modes):
    def arr(v): return v if isinstance(v,list) else [v] if isinstance(v,dict) else []
    devices=[]; seen=set(); groups={}; generic=[]
    for d in arr(raw.get('devices')):
        cat=CLASS.get(text(d.get('Class')).lower(),'Outros'); name=text(d.get('Name')); bus=text(d.get('BusName')); vid=text(d.get('VID')).upper(); pid=text(d.get('PID')).upper(); manufacturer=text(d.get('Manufacturer'))
        product=bus if bus and not GENERIC.search(bus) else name
        if not product: continue
        # Audio endpoints describe the real function more reliably than the USB class.
        if cat in ('Áudio','Áudio / multimídia'):
            if re.search(r'microphone|microfone|\bmic\b',product,re.I): cat='Microfone'
            elif re.search(r'headset|headphone|fone de ouvido|blackshark',product,re.I): cat='Headset / fone'
            elif re.search(r'speaker|alto.falante|caixas de som',product,re.I): cat='Caixas de som'
        row={'category':cat,'name':product,'windows_name':name,'manufacturer_reported':manufacturer,'usb_vendor_hint':VID.get(vid,''),'vid':vid,'pid':pid,'source':'USB bus description' if product==bus else (text(d.get('Source')) or 'Windows PnP'),'generic':bool(GENERIC.search(product))}
        row['group']=text(d.get('Group')) if re.fullmatch(r'device-\d+',text(d.get('Group'))) else ''
        row['group_source']=text(d.get('GroupSource')) if row['group'] else ''
        key=(cat,product.casefold(),vid,pid,row['group'])
        if key in seen: continue
        seen.add(key); devices.append(row)
        if vid and pid: groups.setdefault((vid,pid),[]).append(row)
    # Merge USB composite interfaces only as hints, never invent the physical product.
    for (vid,pid), items in groups.items():
        names=list(dict.fromkeys(x['name'] for x in items if not x['generic'] and x['category'] in ('USB','Mouse','Teclado','HID / controles','Controle','Webcam','Imagem / webcam')))
        if len(names)==1 and len({x['group'] for x in items if x.get('group')})<=1:
            for x in items:
                if x['generic'] and x['category'] in ('Mouse','Teclado','HID / controles','Controle'):
                    x['related_usb_name']=names[0]
    monitors=[]
    for d in arr(raw.get('monitors')):
        brand=text(d.get('Manufacturer')); code=text(d.get('HardwareCode')).upper(); model=text(d.get('Model'))
        monitors.append({'brand':EDID.get(brand.upper(),brand),'edid_vendor':brand,'model':model,'product_code':text(d.get('ProductCode')),'hardware_code':code,'source':'EDID'})
    counts=Counter(x['hardware_code'] for x in monitors)
    modecounts=Counter(t['code'] for m in modes for t in m.get('targets',[]) if t.get('code'))
    for monitor in monitors:
        code=monitor['hardware_code']
        if code and counts[code]==1 and modecounts[code]==1:
            for m in modes:
                if any(t['code']==code for t in m.get('targets',[])) and len(m['targets'])==1:
                    monitor['mode']={k:m[k] for k in ('width','height','hz','primary')}; break
    return {'monitors':monitors,'display_modes':modes,'devices':devices,'gaming_devices':gaming_devices(devices),'issues':raw.get('issues') or []}

def primary_resolution(peripherals):
    modes=(peripherals or {}).get('display_modes') or []
    primary=next((m for m in modes if m.get('primary')),None)
    if primary is None and len(modes)==1: primary=modes[0]
    if primary and primary.get('width') and primary.get('height'):
        return f"{primary['width']}x{primary['height']}"
    return ''

def mode_text(m):
    return f"{m['width']}x{m['height']} @ {m['hz'] if m.get('hz') else '?'} Hz" if m else ''

# Product names come from the observed Windows report, not guessed retail editions.
# Exact VID/PID matches are device-family hints; manual names stay local to the profile.
PRODUCTS = {
    '1532:00C1': ('Mouse','Razer Viper V3 Pro'),
    '28E9:31C5': ('Teclado','NOCLIP'),
    '3142:A010': ('Microfone','Fifine Microphone'),
    '2DC8:6013': ('Controle','8BitDo Ultimate 2'),
    '046D:0825': ('Webcam','Logitech C270'),
    '1B1C:0C57': ('Cooler / water cooler','Corsair Nautilus LCD Cap'),
}
INTERNAL_IDS={'0B05:19AF','04E8:61B3','13D3:3614','174C:2074'}
VIRTUAL=re.compile(r'steam streaming|virtualbox|radmin vpn|wi-fi direct virtual|kernel debug|synthetic gamepad|virtual audio|proxy de servi[cç]o|nvidia high definition audio|realtek high definition audio|aura led|usb root hub|host controller|conector aux interno',re.I)
DISPLAY_CATS=('Mouse','Teclado','Headset / fone','Microfone','Webcam','Controle','Caixas de som','Cooler / water cooler','Mousepad','Gabinete','Outros')

def gaming_devices(devices):
    from collections import defaultdict
    groups=defaultdict(list); unidentified=[]
    for d in devices:
        vp=f"{d.get('vid','')}:{d.get('pid','')}"
        if vp in INTERNAL_IDS: continue
        if VIRTUAL.search(d.get('name','')) or VIRTUAL.search(d.get('manufacturer_reported','')): continue
        if d.get('group') or (d.get('vid') and d.get('pid')):
            groups[(vp,d.get('group') or '')].append(d)
        else: unidentified.append(d)
    # Merge ungrouped supplementary interfaces only when one physical group matches.
    for vp, token in list(groups):
        if token: continue
        matches=[k for k in groups if k[0]==vp and k[1]]
        if len(matches)==1: groups[matches[0]].extend(groups.pop((vp,token)))
        elif len(matches)>1: groups.pop((vp,token))
    result=[]
    def add(cat,name,vp='',group='',confidence='modelo reportado'):
        if cat not in DISPLAY_CATS or not name: return
        result.append(dict(category=cat,name=name,vid_pid=vp,group=group,confidence=confidence))
    for (vp,group),rows in groups.items():
        # Shared/OEM IDs can be reused. Require name evidence for the NOCLIP family.
        known=PRODUCTS.get(vp)
        if known and vp=='28E9:31C5' and not any('noclip' in d.get('name','').casefold() for d in rows): known=None
        if known: add(*known,vp,group,'identificação USB; edição comercial pode exigir confirmação'); continue
        candidates=[]
        for d in rows:
            cat=d.get('category',''); name=d.get('related_usb_name') or d.get('name','')
            if GENERIC.search(name) or not name or VIRTUAL.search(name): continue
            if cat not in DISPLAY_CATS: continue
            # Speakers from microphone endpoints or camera microphones are not separate peripherals.
            if cat=='Microfone' and re.search(r'alto.falante|speaker|webcam|camera|c270',name,re.I): continue
            if cat=='Caixas de som' and re.search(r'microphone|microfone',name,re.I): continue
            candidates.append((cat,name))
        unique=list(dict.fromkeys(candidates))
        categories={c for c,n in unique}
        if len(categories)==1 and unique:
            cat,name=unique[0]; add(cat,name,vp,group,'modelo reportado; confirme')
        elif unique: add('Outros', ' / '.join(dict.fromkeys(n for c,n in unique))[:180],vp,group,'categoria ambígua; confirme')
    for d in unidentified:
        cat=d.get('category',''); name=d.get('name','')
        if cat not in DISPLAY_CATS or d.get('generic') or GENERIC.search(name): continue
        if cat=='Microfone' and re.search(r'alto.falante|speaker|webcam|camera|c270|fifine',name,re.I): continue
        if cat=='Caixas de som' and re.search(r'microphone|microfone',name,re.I): continue
        if any(x['category']==cat and (x['name'].casefold() in name.casefold() or name.casefold() in x['name'].casefold()) for x in result): continue
        if cat=='Headset / fone' and re.search(r'realtek|high definition audio',name,re.I): continue
        add(cat,name,confidence='nome do Windows; confirme')
    return sorted(result,key=lambda x:(DISPLAY_CATS.index(x['category']),x['name'].casefold(),x['group']))

def report_lines(h, manual, full=False):
    def safe(v): return re.sub(r'[\r\n`@<>*_~|\\]',' ',text(v))[:180]
    p=h.get('peripherals') or {}; manual=manual or {}; lines=[]
    for m in p.get('monitors',[]):
        label=' '.join(dict.fromkeys(filter(None,[m.get('brand'),m.get('model') or m.get('hardware_code')])))
        lines.append('Monitor (EDID): '+safe(label)+(f" • {mode_text(m.get('mode'))}" if m.get('mode') else ''))
    if full or not any(m.get('mode',{}).get('primary') for m in p.get('monitors',[])):
        for m in p.get('display_modes',[]):
            lines.append(f"Resolução Windows ({'principal' if m.get('primary') else safe(m['display'])}): {mode_text(m)}")
    gaming=gaming_devices(p.get('devices',[])); counts=Counter(d['category'] for d in gaming)
    consumed=set()
    for d in gaming:
        cat=d['category']; name=d['name']; override=text(manual.get(cat))
        if override and counts[cat]==1:
            lines.append(f'{cat} (confirmado manualmente): {safe(override)}'); consumed.add(cat)
        else:
            suffix=' [confirme]' if 'confirme' in d['confidence'] else ''
            if d.get('vid_pid') and not d.get('group'): suffix+=' [agrupamento por modelo]' 
            lines.append(f'{cat}: {safe(name)}{suffix}')
    for cat,value in manual.items():
        if text(value) and cat not in consumed and cat!='Monitor': lines.append(f'{safe(cat)} (confirmado manualmente): {safe(value)}')
    if text(manual.get('Monitor')): lines.append('Monitor (confirmado manualmente): '+safe(manual['Monitor']))
    for cat in ('Mouse','Teclado'):
        if not text(manual.get(cat)) and not counts[cat]: lines.append(f'{cat}: Não identificado automaticamente; confirme o modelo.')
    for issue in p.get('issues',[]): lines.append('Aviso inventário: '+safe(issue))
    if full:
        lines.extend(['','INVENTÁRIO TÉCNICO • interfaces PnP (não são periféricos distintos)'])
        for d in p.get('devices',[]):
            suffix=''
            if d.get('generic'): suffix+=' [genérico]'
            if d.get('manufacturer_reported'): suffix+=' • Fabricante informado: '+safe(d['manufacturer_reported'])
            if d.get('vid') and d.get('pid'): suffix+=f" • VID/PID {safe(d['vid'])}:{safe(d['pid'])}"
            if d.get('group'): suffix+=' • Grupo local: '+safe(d['group'])
            lines.append(f"{safe(d.get('category'))}: {safe(d.get('name'))}{suffix}")
    return lines
