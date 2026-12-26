// Decode the checked public ZIP member on stdin. Only registered UTC slices are emitted.
// g++ -O3 -std=c++17 -Wall -Wextra -Werror decode.cpp -o decode
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

using i64 = std::int64_t;
using Text = std::string_view;
using Row = std::array<i64, 14>;
constexpr i64 max_i = std::numeric_limits<i64>::max();
struct Slice { int lo, hi, offset; };

static void ensure(bool yes, const char* what) {
    if (!yes) throw std::runtime_error(what);
}
static i64 integer(Text s) {
    i64 v = -1;
    auto r = std::from_chars(s.data(), s.data()+s.size(), v);
    ensure(r.ec == std::errc() && r.ptr == s.data()+s.size() && v >= 0, "bad unsigned integer");
    return v;
}
static i64 ticks(Text s, int precision) {
    auto dot = s.find('.');
    i64 v = integer(s.substr(0, dot));
    Text part = dot == Text::npos ? Text{} : s.substr(dot+1);
    for (int i = 0; i < precision; ++i) {
        int n = static_cast<std::size_t>(i) < part.size() ? part[i]-'0' : 0;
        ensure(0 <= n && n <= 9 && v <= (max_i-9)/10, "bad tick");
        v = v*10 + n;
    }
    for (std::size_t i = precision; i < part.size(); ++i)
        ensure(part[i] == '0', "unexpected precision");
    return v;
}
static Text field(Text& raw) {
    auto i = raw.find(',');
    auto v = raw.substr(0, i);
    raw.remove_prefix(i == Text::npos ? raw.size() : i+1);
    ensure(!v.empty(), "empty column");
    return v;
}
int main(int argc, char** argv) try {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    int endian = 1;
    ensure(*reinterpret_cast<char*>(&endian) == 1, "little endian platform required");
    ensure(argc >= 6 && argc%2 == 0, "kind midnight_ms unit start end ...");
    const bool cash = Text(argv[1]) == "spot";
    ensure(cash || Text(argv[1]) == "perp", "bad market");
    i64 unit = integer(argv[3]);
    ensure(unit == 1 || (cash && unit == 1000), "bad time scale");
    i64 midnight = integer(argv[2]);
    ensure(0 < midnight && midnight < 1800000000000LL && midnight%86400000 == 0, "bad day");
    midnight *= unit;
    int total = 0, last = 0;
    std::vector<Slice> plan;
    for (int i = 4; i < argc; i += 2) {
        i64 a = integer(argv[i]), b = integer(argv[i+1]);
        ensure(last <= a && a < b && b <= 86400, "unordered UTC slices");
        plan.push_back({int(a), int(b), total});
        last = int(b);
        total += int(b-a);
    }
    std::vector<Row> bars(total, Row{});
    std::vector<i64> tail(total);
    std::vector<int> look(86400, -1);
    for (auto s : plan)
        for (int j = s.lo; j < s.hi; ++j) look[j] = s.offset+j-s.lo;
    std::string line;
    i64 before = -1, prior = 0, count = 0, selected = 0, bad_order = 0, gaps = 0, local_gaps = 0;
    while (std::getline(std::cin, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (count == 0 && (line.rfind("id,", 0)==0 || line.rfind("agg_trade_id,", 0)==0)) continue;
        Text text(line);
        i64 id = integer(field(text));
        auto px = field(text), qty = field(text);
        field(text);
        if (cash) field(text);
        i64 ts = integer(field(text));
        auto maker = field(text);
        ensure(id > before && ts >= midnight && ts < midnight+86400000*unit, "bad date or ID order");
        int sec = int((ts-midnight)/(1000*unit));
        if (before >= 0 && id - before != 1) {
            ++gaps;
            if (look[sec] >= 0) ++bars[look[sec]][13];
            for (auto s : plan)
                if (std::min(prior, ts) < midnight+s.hi*1000*unit &&
                    std::max(prior, ts) >= midnight+s.lo*1000*unit) ++local_gaps;
        }
        if (ts < prior) ++bad_order;
        before = id;
        prior = ts;
        ++count;
        int j = look[sec];
        if (j < 0) continue;
        ++selected;
        i64 price = ticks(px, 2), q = ticks(qty, cash ? 8 : 3);
        ensure(price > 0 && q > 0, "nonpositive trade");
        bool sell = maker == "true" || maker == "True" || maker == "1";
        ensure(sell || maker == "false" || maker == "False" || maker == "0", "unrecognized maker");
        Row& x = bars[j];
        if (!x[0] || ts < x[0]) { x[0] = ts; x[1] = price; }
        x[2] = std::max(price, x[2]);
        x[3] = x[3] ? std::min(price, x[3]) : price;
        if (ts >= tail[j]) { tail[j] = ts; x[4] = price; }
        i64& amount = x[sell ? 6 : 5];
        ensure(max_i - amount >= q, "volume overflow");
        amount += q;
        ++x[7];
        x[8] += !sell;
        int p = sell ? 11 : 9;
        if (!x[p] || ts < x[p]) { x[p] = ts; x[p+1] = price; }
    }
    ensure(std::cin.eof() && count > 0, "truncated stdin");
    std::cout.write(reinterpret_cast<const char*>(bars.data()), total*sizeof(Row));
    ensure(bool(std::cout), "failed output");
    std::cerr << count << ' ' << selected << ' ' << gaps << ' ' << local_gaps << ' ' << bad_order << '\n';
    return 0;
} catch (const std::exception& ex) {
    std::cerr << ex.what() << '\n';
    return 1;
}
