// Copy a full UTC day out of an independently verified uncompressed monthly stream.
// The Python driver uses these rows only if the monthly SHA-256 and CSV CRC both match.
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
using i64 = std::int64_t;
using View = std::string_view;

static i64 integer(View source) {
    i64 n = -1;
    auto r = std::from_chars(source.data(), source.data()+source.size(), n);
    if (r.ec != std::errc() || r.ptr != source.end() || n < 0)
        throw std::runtime_error("unexpected integer");
    return n;
}
int main(int argc, char** argv) try {
    if (argc != 4) throw std::runtime_error("month_start month_end day_start");
    i64 begin = integer(argv[1]), end = integer(argv[2]), day = integer(argv[3]);
    constexpr i64 span = 86400000;
    if (day < begin || day+span > end || day%span != 0)
        throw std::runtime_error("day bounds");
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::string row;
    i64 last = -1, ms = -1, read = 0, kept = 0, skipped = 0;
    while (std::getline(std::cin, row)) {
        if (read == 0 && row.rfind("id,",0)==0) continue;
        View fields(row);
        auto part = [&fields]() {
            auto pos = fields.find(',');
            if (!pos || pos == View::npos) throw std::runtime_error("missing field");
            auto head = fields.substr(0,pos);
            fields.remove_prefix(pos+1);
            return head;
        };
        i64 id = integer(part());
        part(); part(); part();
        i64 time = integer(part());
        if (time < begin || time >= end || time < ms || id <= last)
            throw std::runtime_error("time or id");
        if (read && id != last+1) ++skipped;
        ms = time;
        last = id;
        ++read;
        if (day <= time && time < day+span) {
            std::cout << row << '\n';
            ++kept;
        }
    }
    std::cout.flush();
    if (std::cin.bad() || !std::cout.good() || !read) throw std::runtime_error("incomplete");
    std::cerr << read << ' ' << kept << ' ' << skipped << '\n';
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
