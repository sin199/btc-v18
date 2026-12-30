// Aggregate public quarterly trades into minute contracts or 0.001 BTC units.
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

using I = std::int64_t;

static void valid(bool ok) {
    if (!ok) throw std::runtime_error("Invalid quarterly trade");
}

static I integer(std::string_view raw) {
    I k = 0;
    auto result = std::from_chars(raw.begin(), raw.end(), k);
    valid(result.ec == std::errc() && result.ptr == raw.end() && k >= 0);
    return k;
}

static I units(std::string_view raw, I scale) {
    auto dot = raw.find('.');
    const auto whole = integer(raw.substr(0, dot));
    valid(whole < 1000000000);
    I amount = whole * scale;
    if (dot != std::string_view::npos) {
        for (char c : raw.substr(dot+1)) {
            scale /= 10;
            valid(c >= '0' && c <= '9' && (scale || c == '0'));
            amount += (c-'0') * scale;
        }
    }
    valid(amount > 0);
    return amount;
}

struct Row {
    I total = 0, buy = 0, count = 0, last = 0;
};

int main(int argc, char** argv) try {
    valid(argc == 4);
    const I start = integer(argv[1]);
    const I size = integer(argv[2]);
    const I scale = integer(argv[3]);
    valid(size >= 1 && size <= 44640 && (scale == 1 || scale == 1000));
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::vector<Row> bars(static_cast<size_t>(size));
    std::string line;
    I prev = -1, at = -1;
    bool first = true;
    while (std::getline(std::cin, line)) {
        if (first && line.rfind("id,", 0) == 0) {
            first = false;
            continue;
        }
        first = false;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        std::string_view rest(line);
        auto pop = [&rest]() {
            auto i = rest.find(',');
            valid(i != std::string_view::npos);
            auto chunk = rest.substr(0, i);
            rest.remove_prefix(i+1);
            return chunk;
        };
        I id = integer(pop());
        pop(); // price
        I qty = units(pop(), scale);
        pop(); // quote or base quantity
        I t = integer(pop());
        valid((rest == "true" || rest == "false") && prev < id && at <= t && t >= start);
        prev = id;
        at = t;
        auto& row = bars.at(static_cast<size_t>((t-start)/60000));
        row.total += qty;
        row.buy += rest == "false" ? qty : 0;
        ++row.count;
        row.last = t;
    }
    valid(std::cin.eof() && prev >= 0);
    for (const auto& v : bars)
        std::cout << v.total << ',' << v.buy << ',' << v.count << ',' << v.last << '\n';
    valid(!std::cout.fail());
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
