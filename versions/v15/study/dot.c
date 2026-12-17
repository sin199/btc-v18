// Standalone dense projection. No imports. R <= 160, I and O <= 1024.
typedef float vec __attribute__((vector_size(16)));
#define W 1024
#define R 160
float x[R][W],w[W][W],b[W],y[R][W];
vec packed[W][4],out[W][4];
unsigned ptr(int n){
 return (unsigned)(n==0? (void*)x:n==1?(void*)w:n==2?(void*)b:(void*)y);
}
void dot(int r,int in,int cols){
 for(int start=0;start<r;start+=16){
  for(int j=0;j<in;j++)
   for(int m=0;m<16;m++)packed[j][m/4][m%4]=x[start+m][j];
  for(int col=0;col<cols;col++){
   vec a=(vec){b[col],b[col],b[col],b[col]},c=a,d=a,e=a;
   for(int j=0;j<in;j++){
    float v=w[col][j];
    a+=packed[j][0]*v;c+=packed[j][1]*v;d+=packed[j][2]*v;e+=packed[j][3]*v;
   }
   out[col][0]=a;out[col][1]=c;out[col][2]=d;out[col][3]=e;
  }
  for(int m=0;m<16 && start+m<r;m++)
   for(int col=0;col<cols;col++)y[start+m][col]=out[col][m/4][m%4];
 }
}
