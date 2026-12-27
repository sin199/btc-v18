// Count archive inversions, partition on UTC time, verify the specific day independently.
#include <algorithm>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
using i64=std::int64_t;
using V=std::string_view;
struct Deal { i64 id,at; std::string row; };
struct Order {
    i64 n=0, id=-1, at=-1, jumps=0, bad=0, clock=0, reverse=0;
    i64 left=0, right=0, prev=0, curr=0;
    void accept(i64 k,i64 t) {
        if (n && k!=id+1) ++jumps;
        if (k<=id || t<at) {
            if (!bad) {left=id; right=k; prev=at; curr=t;}
            ++bad;
        }
        if (k<=id) ++reverse;
        if (t<at) ++clock;
        ++n; id=k; at=t;
    }
};
static i64 number(V v) {
    i64 n=-1;
    auto last=v.data()+v.size();
    auto z=std::from_chars(v.data(),last,n);
    if (z.ec!=std::errc() || z.ptr!=last || n<0) throw std::runtime_error("bad value");
    return n;
}
int main(int argc,char** argv) try {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    if (argc!=4) throw std::runtime_error("month_start month_end day");
    auto start=number(argv[1]), end=number(argv[2]), day=number(argv[3]);
    constexpr i64 span=86400000;
    if (day%span || day<start || day+span>end) throw std::runtime_error("calendar");
    Order month,selected,final_day;
    std::vector<Deal> part;
    std::string row;
    bool first=true;
    while (std::getline(std::cin,row)) {
        bool skip=first && row.rfind("id,",0)==0;
        first=false;
        if (skip) continue;
        V v(row);
        auto field=[&v]() {
            auto pos=v.find(',');
            if (pos==V::npos || pos==0) throw std::runtime_error("field");
            auto a=v.substr(0,pos);
            v.remove_prefix(pos+1);
            return a;
        };
        i64 id=number(field());
        field(); field(); field();
        i64 ms=number(field());
        if (ms<start || ms>=end) throw std::runtime_error("timestamp outside month");
        month.accept(id,ms);
        if (day<=ms && ms<day+span) {
            selected.accept(id,ms);
            part.push_back(Deal{id,ms,row});
        }
    }
    if (!month.n || std::cin.bad()) throw std::runtime_error("monthly stream");
    if (selected.bad)
        std::sort(part.begin(),part.end(),[](const Deal& a,const Deal& b){return a.id<b.id;});
    for (const auto& r:part) final_day.accept(r.id,r.at);
    if (final_day.bad) throw std::runtime_error("duplicate id or reversed timestamp after sorting");
    for (const auto& r:part) std::cout<<r.row<<'\n';
    std::cout.flush();
    if (!std::cout.good()) throw std::runtime_error("failed writing");
    std::cerr<<month.n<<' '<<selected.n<<' '<<month.jumps<<' '<<month.bad<<' '
             <<month.clock<<' '<<month.reverse<<' '<<month.left<<' '<<month.right<<' '
             <<month.prev<<' '<<month.curr<<' '<<selected.bad<<' '<<selected.clock<<' '
             <<selected.reverse<<' '<<final_day.jumps<<'\n';
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
