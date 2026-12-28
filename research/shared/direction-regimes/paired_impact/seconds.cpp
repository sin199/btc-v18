// Independently group native BTCUSDT trades (not aggTrades) in exchange order.
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
using I = std::int64_t;
using V = std::string_view;
using Bar = std::array<I,7>;

static void ensure(bool ok,const char *msg) {
    if (!ok) throw std::runtime_error(msg);
}
static I number(V text) {
    I n;
    auto end = text.data()+text.size();
    auto r = std::from_chars(text.data(),end,n);
    ensure(r.ec==std::errc() && r.ptr==end && n>=0,"integer");
    return n;
}
static I amount(V s,int scale) {
    I n=0;
    bool point=false;
    int used=0;
    for (char c:s) {
        if (c=='.' && !point) { point=true; continue; }
        ensure(c>='0' && c<='9',"decimal");
        if (point && used==scale) { ensure(c=='0',"tick"); continue; }
        ensure(n<10000000000000000LL,"overflow");
        n=10*n+c-'0';
        if (point) ++used;
    }
    while (used++<scale) { ensure(n<10000000000000000LL,"overflow"); n*=10; }
    ensure(n>0,"nonpositive price or quantity");
    return n;
}
int main(int argc,char **argv) try {
    ensure(argc==3,"expected venue and UTC day (ms)");
    const bool spot=V(argv[1])=="spot";
    ensure(spot || V(argv[1])=="perp","venue");
    const I day=number(argv[2]);
    ensure(day>=1701388800000LL && day<1796083200000LL && day%86400000==0,"UTC stamp");
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::vector<Bar> result(86400,Bar{});
    std::string row;
    I last_id=-1, ts=-1, unit=0, gaps=0, n=0, ties=0;
    while (std::getline(std::cin,row)) {
        if (!row.empty() && row.back()=='\r') row.pop_back();
        if (!n && (row.compare(0,3,"id,")==0 || row.compare(0,9,"trade_id,")==0)) continue;
        V line(row);
        std::array<V,6> f{};
        for (V &v : f) {
            auto ix=line.find(',');
            v=line.substr(0,ix);
            ensure(!v.empty(),"field");
            line=ix==V::npos ? V{} : line.substr(ix+1);
        }
        const I id=number(f[0]), at=number(f[4]);
        if (!n) unit=at>=1000000000000000LL?1000:1;
        ensure(id>last_id && at>=ts && at>=day*unit && at<(day+86400000)*unit,"order/date");
        const auto s=(at-day*unit)/(unit*1000);
        if (n && last_id+1!=id) ++gaps;
        if (at==ts) ++ties;
        ++n; last_id=id; ts=at;
        const I price=amount(f[1],2), qty=amount(f[2],spot?8:3);
        const bool sell=f[5]=="true" || f[5]=="True" || f[5]=="1";
        ensure(sell || f[5]=="false" || f[5]=="False" || f[5]=="0","maker");
        Bar &b=result.at(s);
        if (!b[6]) b[0]=b[1]=b[2]=price;
        if (price>b[1]) b[1]=price;
        if (price<b[2]) b[2]=price;
        b[3]=price;
        ensure(b[4]<=std::numeric_limits<I>::max()-qty,"volume");
        b[4]+=qty;
        if (!sell) b[5]+=qty;
        ++b[6];
    }
    ensure(n>0 && std::cin.eof(),"stream");
    std::cout.write(reinterpret_cast<const char*>(result.data()),result.size()*sizeof(Bar));
    ensure(bool(std::cout),"output");
    std::cerr<<n<<' '<<gaps<<' '<<unit<<' '<<ties<<'\n';
    return 0;
} catch (const std::exception &e) {
    std::cerr<<e.what()<<'\n';
    return 2;
}
