#include <libusb-1.0/libusb.h>
#include <stdlib.h>
#include <unistd.h>
#include <stdint.h>
int chestnut_start(libusb_device_handle *,const char *,const char *,int);
void chestnut_stop(void);
int chestnut_begin_copy(void);
void chestnut_end_copy(void);
int64_t chestnut_latest(int *,int *);
static int mode, counter;
int __wrap_libusb_control_transfer(libusb_device_handle *dev,uint8_t t,uint8_t r,uint16_t v,uint16_t i,unsigned char *b,uint16_t l,unsigned int ms) {
  if (!dev || t!=192 || r!=192 || v || i || l!=8 || ms!=10) _exit(3);
  int m=counter++>=2?mode:0;
  if (m==1 || m==12) return -4;
  if (m==2 || (m==8 && counter==3) || m==9) usleep(8000);
  if (m==10) return -7;
  if (m==11) usleep(51000);
  int mv=(m==3 || m==9)?11899:12500,ma=m==4?9680:m==5?0:4400;
  b[0]=mv;b[1]=mv>>8;b[2]=ma;b[3]=ma>>8;b[4]=m==6;
  return m==7?2:5;
}
int main(int argc,char **argv){
 if(argc!=4)return 1;
 mode=atoi(argv[1]);
 if(chestnut_start((void*)1,argv[2],argv[3],180))return 2;
 if (mode==12) {
   if (chestnut_begin_copy()) return 5;
   usleep(150000); // Stalled GPU must not halt the monitor.
   chestnut_end_copy();
 } else if (mode==13) {
   for(int i=0;i<150;i++) {
     if (chestnut_begin_copy()) return 6;
     usleep(1500);
     chestnut_end_copy();
   }
 }
 usleep(600000);
 int mv,ma;
 int64_t ts=chestnut_latest(&mv,&ma);
 chestnut_stop();
 return ts>0 && mv==12500 && ma==4400 && counter>16 ? 0:4;
}
