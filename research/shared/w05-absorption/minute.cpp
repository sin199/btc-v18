// Aggregate one uncompressed OKX BTC swap daily CSV from stdin to minute rows.
#include <algorithm>
#include <charconv>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

using ll = long long;
using View = std::string_view;

void require(bool ok) {
    if (!ok) throw std::runtime_error("Invalid field, timestamp, or price in OKX archive");
}

View take(View& row) {
    auto at = row.find(',');
    require(at != View::npos && at > 0);
    auto part = row.substr(0, at);
    row.remove_prefix(at + 1);
    return part;
}

template<typename T> T number(View& row) {
    auto token = take(row);
    T value{};
    const char* end = token.data() + token.size();
    auto result = std::from_chars(token.data(), end, value);
    require(result.ec == std::errc{} && result.ptr == end && std::isfinite(value));
    return value;
}

struct Minute {
    ll t = -1, first = 0, last = 0, count = 0, volume = 0, buy = 0;
    double o = 0, h = 0, l = 0, c = 0;
    bool consecutive = true;
    void emit() const {
        if (!count) return;
        std::cout << t << ',' << first << ',' << last << ',' << count << ','
                  << o << ',' << h << ',' << l << ',' << c << ','
                  << volume << ',' << buy << ',' << consecutive << '\n';
    }
};

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::cout << std::setprecision(15);
    std::string line;
    require(bool(std::getline(std::cin,line)));
    require(line.find("instrument_name,trade_id,side,price,size,created_time,")==0);
    Minute m;
    ll prev = 0;
    while (std::getline(std::cin,line)) {
        View row(line);
        require(take(row)=="BTC-USDT-SWAP");
        ll id = number<ll>(row);
        auto side = take(row);
        double price = number<double>(row);
        double size = number<double>(row);
        ll ts = number<ll>(row);
        require((side=="buy" || side=="sell") && price>0 && size>0 && ts>=prev);
        prev = ts;
        // One contract is 0.01 BTC. One millionth of a contract equals one satoshi.
        ll sats = std::llround(size*1e6);
        require(sats>0 && std::abs(size*1e6-sats)<1e-4);
        ll t = ts/60000*60000;
        if (t!=m.t) {
            m.emit();
            m = Minute{};
            m.t = t;
            m.first = id;
            m.o = m.h = m.l = price;
        } else if (m.last+1!=id) {
            m.consecutive = false;
        }
        m.last = id;
        ++m.count;
        m.h = std::max(m.h,price);
        m.l = std::min(m.l,price);
        m.c = price;
        m.volume += sats;
        if (side=="buy") m.buy += sats;
    }
    require(std::cin.eof() && m.count>0);
    m.emit();
}
