#include <cmath>
#include <algorithm>
// Each row holds log(close[t-23:t+1] / close[t]). Futures contain 12
// standardized log closes followed by the standardized delayed entry.
extern "C" void run(int rows, int n,const double* past,const double* vol,const double* paths,int* out) {
 const double U=std::log1p(.01-1e-12),D=std::log1p(-.01+1e-12);
 const double A=std::log1p(.0025-1e-12),B=std::log1p(-.0025+1e-12);
 const double X=std::log1p(.0075-1e-12),Y=std::log1p(-.0075+1e-12);
 const double E=std::log1p(.005-1e-12),F=std::log1p(-.005+1e-12);
 for(int r=0;r<rows;++r) {
   const double *q=past+24*r+23;
   int u=-99,d=-99;
   for(int t=-11;t<=0;t++) {
     double a=q[t]-q[t-12];
     if(a>=U) u=t;
     if(a<=D) d=t;
   }
   bool ku[13]{},kd[13]{};
   double high=0,low=0;
   for(int j=12;j>=2;--j){
     high=std::max(high,q[j-12]);low=std::min(low,q[j-12]);
     ku[j]=high-q[j-12]<A && j-u>12;
     kd[j]=low-q[j-12]>B && j-d>12;
   }
   int *z=out+4*r;
   for(int m=0;m<n;m++) {
     const double *p=paths+13*m;
     for(int side:{1,-1}) {
       double v=vol[r]*side;
       double entry=p[12]*v;
       int direction=((p[11]>p[12])-(p[11]<p[12]))*side;
       bool seenUp=false,seenDown=false;
       for(int j=1;j<=12;j++){
         double a=p[j-1]*v, ret=a-q[j-12];
         if(!seenUp && ret>=U) {
           if(ku[j] && a>=X && a-entry>=E){z[0]++;z[2]+=direction;}
           seenUp=true;
         }
         if(!seenDown && ret<=D) {
           if(kd[j] && a<=Y && a-entry<=F){z[1]++;z[3]+=direction;}
           seenDown=true;
         }
         if(seenUp && seenDown)break;
       }
     }
   }
 }
}
