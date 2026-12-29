// Emit the ID of the first recorded transaction per UTC minute, its delay, cents and daily count.
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>

using Number = std::int64_t;

static void valid(bool test) {
    if (!test) throw std::runtime_error("Invalid BTCUSDT daily trade record");
}

static Number integer(const char*& ptr, const char* limit) {
    Number n{};
    const auto parsed = std::from_chars(ptr, limit, n);
    valid(parsed.ec == std::errc() && n >= 0);
    ptr = parsed.ptr;
    return n;
}

static Number cents(const char* ptr, const char* stop) {
    Number p = integer(ptr, stop);
    valid(p < 1000000000);
    p *= 100;
    if (ptr < stop && *ptr == '.') {
        ++ptr;
        int factor = 10;
        while (ptr < stop && *ptr != ',') {
            const int amount = *ptr++ - '0';
            valid(amount >= 0 && amount <= 9 && (factor || !amount));
            p += amount * factor;
            factor /= 10;
        }
    }
    valid(ptr < stop && *ptr == ',' && p > 0);
    return p;
}

struct First {
    Number id{0};
    Number lag{60000};
    Number price{0};
    Number count{0};
};

int main(int argc, char* argv[]) try {
    valid(argc == 2);
    auto day = std::stoll(argv[1]);
    valid(day >= 1701388800000LL && day < 1796083200000LL && day % 86400000 == 0);
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::array<First, 1440> table;
    std::string line;
    Number last = 0;
    Number now = day;
    while (std::getline(std::cin, line)) {
        if (last == 0 && line.rfind("id,", 0) == 0) continue;
        const char* cursor = line.data();
        const char* end = cursor + line.size();
        const auto id = integer(cursor, end);
        valid(id > last && cursor < end && *cursor++ == ',');
        const char* start = cursor;
        for (int col = 0; col < 3; ++col) {
            while (cursor < end && *cursor != ',') ++cursor;
            valid(cursor < end);
            ++cursor;
        }
        const Number ms = integer(cursor, end);
        valid(cursor < end && *cursor == ',' && now <= ms && ms < day + 86400000);
        const auto minute = (ms-day)/60000;
        auto& bucket = table.at(minute);
        if (bucket.count++ == 0) {
            bucket.id = id;
            bucket.lag = ms-day-60000*minute;
            bucket.price = cents(start, end);
        }
        now = ms;
        last = id;
    }
    valid(last > 0 && std::cin.eof());
    std::cout << "minute,trade_id,delay,price,count\n";
    for (size_t i = 0; i < table.size(); ++i) {
        const auto& x = table.at(i);
        std::cout << i << ',' << x.id << ',' << x.lag << ',' << x.price << ',' << x.count << '\n';
    }
    valid(!std::cout.fail());
    return 0;
} catch (const std::exception& ex) {
    std::cerr << ex.what() << '\n';
    return 1;
}
