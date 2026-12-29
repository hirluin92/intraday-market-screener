// Offline price paths for independent orders. Work in signed prices (higher is better).
// x: start minute, last minute (market liquidation at its open), scan, hold,
//    side, entry limit, initial stop, target 1 and target 2.
// y: final minute, entry minute (-1 if expired), entry, exit 1, exit 2,
//    first exit minute, exit reasons (1 target, 2 stop, 3 time, 4 trailing),
//    minutes missing while working. All indices into the same session grid.
#include <algorithm>
#include <cmath>
extern "C" int evaluate(int n, int m, const double* bars, const double* x, double* y, int trail) {
  for (int i=0; i<n; ++i, x+=9, y+=9) {
    const int a=x[0], z=x[1], scan=x[2], hold=x[3];
    if(a<0 || z>=m || z<a || scan<1 || hold<1) return -1;
    const double d=x[4], e=d*x[5], s0=d*x[6], t1=d*x[7], t2=d*x[8], r=e-s0;
    if(!(r>0 && t1>e && t2>=t1 && (d==1 || d==-1))) return -2;
    int end=std::min(z-1,a+scan-1);
    y[0]=end; y[1]=-1;
    double f=e, s=s0;
    bool first=false;
    for(int k=a; k<=end; ++k) {
      const auto b=bars+4*k;
      if(!std::isfinite(b[0])) {
        y[8]+=1;
        if(k==end && y[1]>=0 && end<z) ++end;
        continue;
      }
      const double o=d*b[0], hi=d*b[d>0?1:2], lo=d*b[d>0?2:1], c=d*b[3];
      if(y[1]<0) {
        // Require a through print. Marketable limits take the better open.
        if(lo>=e-1e-8) continue;
        f=std::min(e,o);
        y[1]=k; y[2]=f*d;
        end=std::min(z,k+hold);
      }
      y[0]=k;
      double out=0;
      int reason=0;
      // Do not use any high/low at or after the liquidation open.
      // No credit for a pre-fill high on a limit touched intraminute.
      double proven=(k==int(y[1]) && o>e) ? c : hi;
      if(k==end) {out=o;reason=3;}
      else if(lo<=s) {out=std::min(s,o);reason=s>s0 ? 4:2;}
      else if(proven>t2+1e-8) {out=t2;reason=1;}
      if(!first && ((reason==0 && proven>t1+1e-8) || reason==1)) {
        first=true;y[3]=t1*d;y[5]=k;y[6]=1;
      }
      if(reason) {
        if(!first) {y[3]=out*d;y[5]=k;y[6]=reason;}
        y[4]=out*d;y[7]=reason;
        break;
      }
      // Config D approximation: completed one-minute close, effective next minute.
      if(trail) {
        for(int j=5;j>=1;--j) if(c-e>=j*.5*r) {
          s=std::max(s,e+std::round(100*(j-1)*.5*r)/100.0);
          break;
        }
      }
    }
    if(y[1]>=0 && y[7]==0) return -3;
  }
  return 0;
}
