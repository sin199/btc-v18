// Decode BTCUSDT public day files. Emit only selected millisecond OHLCs and minute checks.
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Int = std::int64_t;
using Item = std::array<std::int32_t,6>;

void require(bool ok) {
    if (!ok) throw std::runtime_error("invalid public trade or interval");
}

Int number(const char*& it, const char* stop) {
    Int n{};
    auto r = std::from_chars(it, stop, n);
    require(r.ec == std::errc() && n >= 0);
    it = r.ptr;
    return n;
}

void comma(const char*& it, const char* stop) {
    require(it < stop && *it++ == ',');
}

int cents(const char*& it, const char* stop) {
    auto whole = number(it, stop);
    require(whole < 10000000);
    Int price = whole*100;
    if (it < stop && *it == '.') {
        ++it;
        int factor = 10;
        require(it < stop && *it != ',');
        while (it < stop && *it != ',') {
            int digit = *it++-'0';
            require(digit >= 0 && digit <= 9 && (factor || digit == 0));
            price += digit*factor;
            factor /= 10;
        }
    }
    require(price > 0);
    comma(it, stop);
    return static_cast<int>(price);
}

int main(int argc, char** argv) try {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    require(argc >= 4 && argc % 2 == 0);
    const Int day = std::stoll(argv[1]);
    require(day >= 1701388800000LL && day < 1796083200000LL && day % 86400000 == 0);
    std::vector<std::pair<int,int>> keep;
    for (int k=2; k<argc; k+=2) {
        int a = std::stoi(argv[k]), b = std::stoi(argv[k+1]);
        require(0 <= a && a < b && b <= 86400000 && (keep.empty() || a > keep.back().second));
        keep.emplace_back(a,b);
    }
    Int hits = 0, priorId = -1, priorMs = -1, holes = 0, here = 0;
    std::array<std::array<Int,3>,1440> minutes{};
    Item bucket{};
    std::size_t i = 0;
    std::string line;
    auto flush = [&] {
        if (bucket[5]) std::cout.write(reinterpret_cast<const char*>(bucket.data()), sizeof(bucket));
    };
    bool firstLine = true;
    while (std::getline(std::cin, line)) {
        if (firstLine && line.rfind("id,price,", 0) == 0) {
            firstLine = false;
            continue;
        }
        firstLine = false;
        const char* cursor = line.data();
        const char* stop = cursor+line.size();
        Int id = number(cursor, stop);
        comma(cursor, stop);
        int px = cents(cursor, stop);
        for (int n=0; n<2; ++n) {
            require(cursor != stop && *cursor != ',');
            while (cursor < stop && *cursor != ',') ++cursor;
            comma(cursor, stop);
        }
        Int t = number(cursor, stop);
        comma(cursor, stop);
        require(t >= day && t < day+86400000 && t >= priorMs && id > priorId && cursor != stop);
        bool gap = hits && id != priorId+1;
        holes += gap;
        priorId = id;
        priorMs = t;
        ++hits;
        int tick = static_cast<int>(t-day);
        auto& m = minutes.at(tick/60000);
        if (!m[2]++) {
            m[0] = t;
            m[1] = px;
        }
        while (i < keep.size() && tick >= keep[i].second) ++i;
        if (i == keep.size() || tick < keep[i].first) continue;
        here += gap;
        if (bucket[5] && tick == bucket[0]) {
            bucket[2] = std::max(bucket[2],px);
            bucket[3] = std::min(bucket[3],px);
            bucket[4] = px;
            ++bucket[5];
        } else {
            flush();
            bucket = {tick,px,px,px,px,1};
        }
    }
    require(std::cin.eof() && hits > 0);
    flush();
    std::cout.write(reinterpret_cast<const char*>(minutes.data()), sizeof(minutes));
    std::cout.flush();
    require(std::cout.good());
    std::cerr << hits << " " << holes << " " << here << "\n";
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
}
