OMNI CLI Shell  omni 0.49.0
  CLI     : C:\Users\Geehy\AppData\Local\Programs\OMNI CLI\bin\omni.exe
  管理员  : 是
  后端 bus: 运行中 端口=58215 pid=24944 版本=0.2.1（后端已提权）

  omni --help                    查看命令
  omni usb capture start --device '\\.\USBPcap1'   抓包（需管理员）
  omni usb capture transfers --follow              实时看 URB

PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni backend start bus
后端（bus）已在运行: 端口=58215（复用现有后端，未重复启动）
PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni backend stop bus
后端（bus）已停止: 端口=58215  pid=24944
PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni backend start bus
后端（bus）已启动: pid=34200 端口=56683
PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni usb list
VID:PID        描述                         驱动服务  所属 hub  抓包地址
-------------  ---------------------------  --------  --------  --------
-:-            USB 根集线器(USB 3.0)        USBHUB3   USBPcap2  -
0x046D:0xC542  USB 输入设备                 HidUsb    USBPcap2  -
0x04F2:0xB7B4  Camera DFU Device            WINUSB    USBPcap2  -
0x04F2:0xB7B4  Integrated IR Camera         usbvideo  USBPcap2  -
0x04F2:0xB7B4  Integrated Camera            usbvideo  USBPcap2  -
0x8087:0x0033  英特尔(R) 无线 Bluetooth(R)  BTHUSB    USBPcap2  -
0x04F2:0xB7B4  USB Composite Device         usbccgp   USBPcap2  -
-:-            USB 根集线器(USB 3.0)        USBHUB3   USBPcap1  -
PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni usb capture start --device '\\.\USBPcap2'
已开始捕获 \\.\USBPcap2
抓包文件: C:\Users\Geehy\AppData\Local\Temp\omni-bus\captures\usb-20261124-170140.pcap
提示: 建议先开始捕获再插拔目标设备，这样能抓到完整枚举。
PS C:\Users\Geehy\AppData\Local\Programs\OMNI CLI> omni usb capture transfers --follow
等待传输…（Ctrl+C 结束）
ID      时间          设备   端点    Phase   长度    状态        数据                       描述
------  ------------  -----  ------  ------  ------  ----------  -------------------------  ----------------------------
305     17:02:00.196  2.26   0x82    IN      7       SUCCESS     01 00 05 00 FE FF 00
306     17:02:00.200  2.26   0x82    IN      7       SUCCESS     01 00 04 00 FF FF 00
307     17:02:00.204  2.26   0x82    IN      7       SUCCESS     01 00 06 00 FF FF 00
308     17:02:00.208  2.26   0x82    IN      7       SUCCESS     01 00 08 00 FD FF 00
309     17:02:00.212  2.26   0x82    IN      7       SUCCESS     01 00 0A 00 FE FF 00
310     17:02:00.216  2.26   0x82    IN      7       SUCCESS     01 00 0D 00 FD FF 00
311     17:02:00.228  2.26   0x82    IN      7       SUCCESS     01 00 0D 00 FE FF 00
312     17:02:00.232  2.26   0x82    IN      7       SUCCESS     01 00 0D 00 FF FF 00
313     17:02:00.244  2.26   0x82    IN      7       SUCCESS     01 00 0D 00 FF FF 00
314     17:02:00.248  2.26   0x82    IN      7       SUCCESS     01 00 0B 00 FF FF 00
315     17:02:00.252  2.26   0x82    IN      7       SUCCESS     01 00 0E 00 FE FF 00
316     17:02:00.256  2.26   0x82    IN      7       SUCCESS     01 00 08 00 FF FF 00
317     17:02:00.260  2.26   0x82    IN      7       SUCCESS     01 00 04 00 FF FF 00
318     17:02:00.268  2.26   0x82    IN      7       SUCCESS     01 00 03 00 00 00 00
319     17:02:00.276  2.26   0x82    IN      7       SUCCESS     01 00 01 00 00 00 00
320     17:02:00.428  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00
321     17:02:00.436  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00
322     17:02:00.444  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00
323     17:02:00.452  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 01 00 00
324     17:02:00.460  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00
325     17:02:00.468  2.26   0x82    IN      7       SUCCESS     01 00 FE FF 01 00 00
326     17:02:00.476  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00
327     17:02:00.484  2.26   0x82    IN      7       SUCCESS     01 00 FF FF 00 00 00