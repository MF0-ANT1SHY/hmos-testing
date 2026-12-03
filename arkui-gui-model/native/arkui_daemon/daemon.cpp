// Persistent OHOS system-ability and accessibility client for emulator test slots.
#include <arpa/inet.h>
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>
#include <regex>
#include <sstream>
#include <thread>
#include "iservice_registry.h"
#include "system_ability_definition.h"
#include "system_ui_controller.h"
#include "test_server_client.h"
#include "ui_driver.h"

using nlohmann::json;
using namespace OHOS;
using namespace OHOS::uitest;
namespace
{
constexpr size_t LIMIT = 32 * 1024 * 1024;
std::mutex wmLock, uiLock;

std::string readStream(FILE *f)
{
    std::string result;
    char buf[16384];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) != 0) {
        if (result.size() + n > LIMIT)
            throw std::runtime_error("output too large");
        result.append(buf, n);
    }
    if (ferror(f))
        throw std::runtime_error("read failed");
    return result;
}

std::string dump(const std::vector<std::u16string> &args)
{
    static sptr<IRemoteObject> wm;
    if (!wm || wm->IsObjectDead()) {
        auto sam = SystemAbilityManagerClient::GetInstance().GetSystemAbilityManager();
        if (sam)
            wm = sam->GetSystemAbility(WINDOW_MANAGER_SERVICE_ID);
    }
    if (!wm)
        throw std::runtime_error("WindowManagerService unavailable");
    int fd = memfd_create("arkui-wms", MFD_CLOEXEC);
    if (fd < 0)
        throw std::runtime_error("memfd_create failed");
    std::unique_ptr<FILE, decltype(&fclose)> stream(fdopen(fd, "r"), fclose);
    if (!stream) {
        close(fd);
        throw std::runtime_error("fdopen failed");
    }
    if (wm->Dump(fd, args) != 0 || lseek(fd, 0, SEEK_SET) < 0)
        throw std::runtime_error("WMS dump failed");
    return readStream(stream.get());
}

json probe(const json &q)
{
    std::lock_guard lock(wmLock);
    std::string windows = dump({u"-a"});
    static const std::regex focus(R"(Focus window:\s*(\d+))");
    static const std::regex owner(R"(\bbundleName:\s*([^\s,;]+))");
    std::smatch m;
    json result = {{"win_id", nullptr}, {"in_foreground", false}, {"fe_raw", ""},
                   {"nav_raw", ""},     {"ov_raw", ""},           {"insp_raw", ""}};
    if (!std::regex_search(windows, m, focus))
        return result;
    std::string id = m[1], bundle = q.at("bundle");
    result["win_id"] = std::stoi(id);
    auto read = [&](const char *key, const char16_t *section) {
        auto raw = dump({u"-w", std::u16string(id.begin(), id.end()), section});
        auto header = raw.substr(0, raw.find("|->"));
        static const std::regex wrongState(R"(\bIs(?:Visible|Focused):\s*(?:false|0)\b)", std::regex::icase);
        static const std::regex winId(R"(\bWinId:\s*(\d+))");
        if (!std::regex_search(header, m, owner) || m[1] != bundle ||
            (std::regex_search(header, m, winId) && m[1] != id) || std::regex_search(header, wrongState))
            return false;
        if (key)
            result[key] = std::move(raw);
        return true;
    };
    const bool runtime = q.value("include_runtime", true);
    const bool inspector = q.value("include_inspector", true);
    if (!runtime && !inspector && !read(nullptr, u"-frontend"))
        return result;
    if (runtime &&
        !(read("fe_raw", u"-frontend") && read("nav_raw", u"-navigation") && read("ov_raw", u"-overlay")))
        return result;
    if (inspector && !read("insp_raw", u"-inspector"))
        return result;
    result["in_foreground"] = true;
    return result;
}

// The accessibility test ability has one owner. Keep it across RPCs, but let
// the CLI reclaim it if the host disconnects and needs the HDC fallback.
class UiLease
{
  public:
    void acquire()
    {
        std::lock_guard lock(uiLock);
        if (held_)
            return;
        if (!users_) {
            auto ctrl = std::make_unique<SysUiController>();
            int user = testserver::TestServerClient::GetInstance().GetUserIdByDisplayId(0);
            if (user >= 0)
                ctrl->SetActiveUser(user);
            controller_ = ctrl.get();
            UiDriver::RegisterController(std::move(ctrl));
        }
        ++users_;
        held_ = true;
    }

    ~UiLease()
    {
        std::lock_guard lock(uiLock);
        if (held_ && --users_ == 0) {
            controller_ = nullptr;
            UiDriver::RegisterController(nullptr);
        }
    }

    // Read physical page and touchable window bounds, not the widget tree.
    // This also checks WMS ownership against accessibility after the WMS read.
    json inspectorWindow(int id, const std::string &bundle)
    {
        acquire();
        std::lock_guard lock(uiLock);
        std::map<int32_t, std::vector<Window>> windows;
        controller_->GetUiWindows(windows, 0, true, true);
        for (const auto &win : windows[0]) {
            if (win.id_ != id || win.bundleName_ != bundle || !win.focused_)
                continue;
            const auto &b = win.bounds_;
            for (const auto &cover : win.invisibleBoundsVec_) {
                // A floating occluder cannot be represented by one viewport.
                bool edgeX = cover.left_ <= b.left_ || cover.right_ >= b.right_;
                bool edgeY = cover.top_ <= b.top_ || cover.bottom_ >= b.bottom_;
                bool fullX = cover.left_ <= b.left_ && cover.right_ >= b.right_;
                bool fullY = cover.top_ <= b.top_ && cover.bottom_ >= b.bottom_;
                if (!(fullX && edgeY) && !(fullY && edgeX))
                    return nullptr;
            }
            const auto &v = win.visibleBounds_;
            return {{"viewport", {v.left_, v.top_, v.right_, v.bottom_}},
                    {"page", win.pagePath_}, {"ability", win.abilityName_}};
        }
        return nullptr;
    }

  private:
    bool held_ = false;
    inline static SysUiController *controller_ = nullptr; // owned by UiDriver while leased
    inline static unsigned users_ = 0;
};

json ui(const json &q, UiLease &lease)
{
    lease.acquire();
    std::lock_guard lock(uiLock);
    UiDriver driver;
    ApiCallErr err(uitest::NO_ERROR);
    json data;
    if (q.at("op") == "display_size") {
        Point size = driver.GetDisplaySize(err);
        data = {size.px_, size.py_};
    } else if (q.at("op") == "dump_layout") {
        DumpOption opt;
        driver.DumpUiHierarchy(data, opt, err);
    } else {
        const auto &a = q.at("action");
        std::string kind = a.at("kind");
        UiOpArgs args;
        Point from(a.value("x", 0), a.value("y", 0));
        if (kind == "click" || kind == "long_click")
            driver.PerformTouch(GenericClick(kind == "click" ? TouchOp::CLICK : TouchOp::LONG_CLICK, from),
                                args, err);
        else if (kind == "swipe") {
            args.swipeVelocityPps_ = std::clamp(a.value("velocity", 800), 200, 40000);
            driver.PerformTouch(GenericSwipe(TouchOp::SWIPE, from, Point(a.at("x2"), a.at("y2"))), args, err);
        } else if (kind == "back")
            driver.TriggerKey(Back(), args, err);
        else if (kind == "key") {
            auto keys = a.at("keys").get<std::vector<std::string>>();
            if (keys.size() == 1 && keys[0] == "Back")
                driver.TriggerKey(Back(), args, err);
            else if (keys.size() == 1 && keys[0] == "Home")
                driver.TriggerKey(Home(), args, err);
            else if (keys.size() == 1 && keys[0] == "Power")
                driver.TriggerKey(Power(), args, err);
            else {
                if (keys.empty() || keys.size() > 3)
                    throw std::invalid_argument("expected 1-3 keys");
                int codes[3] = {};
                for (size_t i = 0; i < keys.size(); ++i) {
                    size_t end;
                    codes[i] = std::stoi(keys[i], &end);
                    if (end != keys[i].size() || codes[i] <= 0)
                        throw std::invalid_argument("invalid key");
                }
                if (keys.size() == 1)
                    driver.TriggerKey(AnonymousSingleKey(codes[0]), args, err);
                else
                    driver.TriggerKey(CombinedKeys(codes[0], codes[1], codes[2]), args, err);
            }
        } else if (kind == "text" || kind == "clear_and_text") {
            bool clear = kind == "clear_and_text" || a.value("clear", true);
            if (from.px_ || from.py_)
                driver.PerformTouch(GenericClick(TouchOp::CLICK, from), args, err);
            if (clear && err.code_ == uitest::NO_ERROR)
                driver.TriggerKey(CombinedKeys(2072, 2000, 0), args, err);
            if (clear && err.code_ == uitest::NO_ERROR)
                driver.TriggerKey(AnonymousSingleKey(2055), args, err);
            if (err.code_ == uitest::NO_ERROR && !a.at("text").get<std::string>().empty())
                driver.InputText(a.at("text").get<std::string>(), err, args);
        } else
            throw std::runtime_error("unsupported native input");
    }
    if (err.code_ != uitest::NO_ERROR)
        throw std::runtime_error(err.message_);
    return data;
}

std::string quote(const std::string &s)
{
    std::string out = "'";
    for (char c : s) {
        if (c == '\'')
            out += "'\\''";
        else
            out += c;
    }
    return out + "'";
}

json shell(const std::string &cmd, int seconds)
{
    auto wrapped =
        "timeout " + std::to_string(std::clamp(seconds, 1, 3600)) + " sh -c " + quote(cmd) + " 2>&1";
    FILE *f = popen(wrapped.c_str(), "r");
    if (!f)
        throw std::runtime_error("shell unavailable");
    std::string output;
    try {
        output = readStream(f);
    } catch (...) {
        pclose(f);
        throw;
    }
    int status = pclose(f);
    return {{"exit_code", WIFEXITED(status) ? WEXITSTATUS(status) : 128}, {"output", output}};
}

std::string windows(const std::string &bundle)
{
    std::lock_guard lock(wmLock);
    auto table = dump({u"-a"});
    if (bundle.empty())
        return table;
    std::istringstream rows(table);
    std::string row, pids;
    while (std::getline(rows, row)) {
        std::istringstream fields(row);
        std::string window, process;
        int display, pid;
        if (!(fields >> window >> display >> pid) || pid <= 0)
            continue;
        std::ifstream cmdline("/proc/" + std::to_string(pid) + "/cmdline");
        if (std::getline(cmdline, process, '\0') && process == bundle)
            pids += " " + std::to_string(pid);
    }
    return table + "\nTargetPids " + bundle + ":" + pids + "\n";
}

json crashSources(const json &q)
{
    std::string bundle = q.at("bundle");
    if (!std::regex_match(bundle, std::regex("[A-Za-z0-9_.]+")))
        throw std::runtime_error("invalid bundle");
    double since = q.at("since_ts");
    const char *dir = "/data/log/faultlog/faultlogger";
    std::unique_ptr<DIR, decltype(&closedir)> entries(opendir(dir), closedir);
    if (!entries)
        throw std::runtime_error("cannot list faultlogger directory");
    std::string files;
    while (auto ent = readdir(entries.get())) {
        std::string name = ent->d_name;
        auto dash = name.find('-');
        if (dash == std::string::npos)
            continue;
        auto kind = name.substr(0, dash);
        auto prefix = name.substr(dash + 1, bundle.size() + 1);
        if (kind != "cppcrash" && kind != "jscrash" && kind != "appfreeze")
            continue;
        if (prefix != bundle + "-" && prefix != bundle + ":") {
            // Some faultlogger builds use PID-based names; establish ownership from the header.
            std::ifstream report(std::string(dir) + "/" + name);
            bool owned = false;
            std::string header;
            for (int i = 0; i < 64 && std::getline(report, header); ++i) {
                for (auto field : {"Module name:", "Process name:"}) {
                    if (header.rfind(field, 0) != 0)
                        continue;
                    std::istringstream value(header.substr(strlen(field)));
                    std::string process;
                    value >> process;
                    owned = process.substr(0, process.find(':')) == bundle;
                    break;
                }
                if (owned)
                    break;
            }
            if (!owned)
                continue;
        }
        struct stat st;
        if (fstatat(dirfd(entries.get()), ent->d_name, &st, 0) == 0 &&
            st.st_mtim.tv_sec + st.st_mtim.tv_nsec / 1e9 >= since)
            files += name + "\n";
    }
    double cursor = q.value("log_since", since);
    FILE *pipe = popen("hilog -x -v epoch", "r");
    if (!pipe)
        throw std::runtime_error("hilog unavailable");
    std::string logs;
    char *line = nullptr;
    size_t capacity = 0;
    while (getline(&line, &capacity, pipe) >= 0) {
        if (strtod(line, nullptr) < cursor)
            continue;
        if (strstr(line, bundle.c_str()) || strstr(line, "/AppKit:") || strstr(line, "/Faultlogger_Base:") ||
            strstr(line, " F ") || strstr(line, "/ArkCompiler:"))
            logs += line;
        if (logs.size() > LIMIT)
            break;
    }
    free(line);
    int status = pclose(pipe);
    if (logs.size() > LIMIT || status != 0)
        throw std::runtime_error("incomplete hilog read");
    return {{"files", {{"exit_code", 0}, {"output", files}}},
            {"hilog", {{"exit_code", 0}, {"output", logs}}}};
}

json dispatch(const json &q, UiLease &lease)
{
    std::string op = q.at("op");
    if (op == "ping")
        return "pong";
    if (op == "probe_fused") {
        auto result = probe(q);
        if (q.value("include_inspector", true) && result.at("in_foreground").get<bool>()) {
            result["window"] = lease.inspectorWindow(result.at("win_id"), q.at("bundle"));
            if (result["window"].is_null())
                result["in_foreground"] = false;
        }
        return result;
    }
    if (op == "windows")
        return windows(q.value("bundle", std::string()));
    if (op == "display_size" || op == "dump_layout" || op == "input")
        return ui(q, lease);
    if (op == "shell")
        return shell(q.at("cmd"), q.value("timeout_s", 30));
    if (op == "crashes")
        return crashSources(q);
    throw std::runtime_error("unknown op");
}

void serve(int fd, std::string token)
{
    std::unique_ptr<FILE, decltype(&fclose)> in(fdopen(fd, "r"), fclose);
    if (!in) {
        close(fd);
        return;
    }
    UiLease lease;
    std::string line;
    int c;
    while ((c = fgetc(in.get())) != EOF) {
        if (c != '\n') {
            if (line.size() >= 1024 * 1024)
                return;
            line.push_back(static_cast<char>(c));
            continue;
        }
        json reply;
        try {
            auto q = json::parse(line);
            if (q.at("token") != token)
                return;
            reply["result"] = dispatch(q, lease);
        } catch (const std::exception &e) {
            reply = {{"error", e.what()}};
        }
        line.clear();
        auto wire = reply.dump(-1, ' ', false, json::error_handler_t::replace) + "\n";
        for (size_t n = 0; n < wire.size();) {
            auto sent = send(fd, wire.data() + n, wire.size() - n, MSG_NOSIGNAL);
            if (sent <= 0)
                return;
            n += sent;
        }
    }
}
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 4) {
        fprintf(stderr, "usage: arkui_daemon TOKEN_FILE [PORT [BIND_IP]]\n");
        return 2;
    }
    std::string token;
    std::ifstream(argv[1]) >> token;
    if (token.size() < 32) {
        fprintf(stderr, "expected private 32+ character token\n");
        return 2;
    }
    int port = argc > 2 ? atoi(argv[2]) : 19527;
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    if (port < 1 || port > 65535 || inet_pton(AF_INET, argc > 3 ? argv[3] : "127.0.0.1", &addr.sin_addr) != 1)
        return 2;
    int listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0), one = 1;
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    if (::bind(listener, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) || listen(listener, 8)) {
        perror("listen");
        return 1;
    }
    while (true) {
        int fd = accept4(listener, nullptr, nullptr, SOCK_CLOEXEC);
        if (fd < 0) {
            if (errno == EINTR)
                continue;
            perror("accept");
            return 1;
        }
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
        std::thread(serve, fd, token).detach();
    }
}
