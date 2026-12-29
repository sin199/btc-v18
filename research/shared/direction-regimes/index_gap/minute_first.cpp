// Independent full-day minute opener. Emit [time in milliseconds, cents, count] for every minute.
// Native trades must be sorted by ID and nondecreasing in time. Keep the first ID on a tie.
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

using Integer = std::int64_t;
using Text = std::string_view;

void ensure(bool pass, const char* message) {
    if (!pass) throw std::runtime_error(message);
}

Integer number(Text s) {
    Integer n = 0;
    auto last = s.data() + s.size();
    auto r = std::from_chars(s.data(), last, n);
    ensure(r.ec == std::errc{} && r.ptr == last && n >= 0, "integer");
    return n;
}

Integer price(Text s) {
    auto dot = s.find('.');
    auto whole = number(s.substr(0, dot));
    ensure(whole < 1000000000, "bad price");
    Integer cents = whole * 100;
    if (dot != Text::npos) {
        Text fraction = s.substr(dot+1);
        for (size_t i = 0; i < fraction.size(); ++i) {
            int digit = fraction[i] - '0';
            ensure(digit >= 0 && digit <= 9 && (i < 2 || !digit), "non-cent precision");
            cents += digit * (i == 0 ? 10 : 1);
        }
    }
    ensure(cents > 0, "zero price");
    return cents;
}

int main(int argc, char** argv) try {
    ensure(argc == 2, "usage: minute_first UTC_MIDNIGHT_MS");
    auto base = number(argv[1]);
    ensure(base % 86400000 == 0 && base >= 1701388800000LL && base < 1796083200000LL, "day");
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::array<std::array<Integer,3>,1440> candles{};
    std::string row;
    Integer last_id=-1, last_time=-1, n=0, gaps=0;
    while (std::getline(std::cin,row)) {
        if (!n && row.compare(0,3,"id,")==0) continue;
        auto cut = row.find(',');
        ensure(cut != std::string::npos,"no ID");
        auto id = number(Text(row).substr(0,cut));
        auto back = row.rfind(',');
        ensure(back != std::string::npos && back > cut+1,"no maker");
        auto front = row.rfind(',',back-1);
        ensure(front != std::string::npos && front > cut,"no timestamp");
        auto ms = number(Text(row).substr(front+1,back-front-1));
        ensure(ms >= base && ms < base+86400000 && ms >= last_time && id > last_id,"ordering");
        if (n && id != last_id+1) ++gaps;
        auto& candle = candles.at((ms-base)/60000);
        if (!candle[2]) {
            auto stop = row.find(',',cut+1);
            ensure(stop != std::string::npos && stop < front,"price");
            candle[0] = ms;
            candle[1] = price(Text(row).substr(cut+1,stop-cut-1));
        }
        ++candle[2];
        last_time = ms;
        last_id = id;
        ++n;
    }
    ensure(n > 0 && std::cin.eof(),"read failure");
    std::cout.write(reinterpret_cast<const char*>(candles.data()), sizeof(candles));
    ensure(bool(std::cout),"write failure");
    std::cerr << n << ' ' << gaps << '\n';
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 2;
}
