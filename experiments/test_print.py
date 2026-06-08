from escpos.printer import Usb

VENDOR_ID = 0x0FE6
PROD_ID   = 0x811E

p = Usb(VENDOR_ID, PROD_ID)
p.text("Hello Slipstream!\n")
for i in range(5):
    p.text(f"Counting to {i + 1}{'.' if i == 4 else '...'}\n")
p.cut()
