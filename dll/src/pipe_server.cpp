#include "pipe_server.h"

#include <string>

#include "log.h"

namespace chunirpc {
namespace {

constexpr DWORD kPipeBufferSize = 8 * 1024;

bool WriteLine(HANDLE pipe, const std::string& payload) {
    std::string line = payload;
    line.push_back('\n');

    DWORD written = 0;
    if (!WriteFile(pipe, line.data(), static_cast<DWORD>(line.size()), &written, nullptr)) {
        return false;
    }
    return written == line.size();
}

}  // namespace

PipeServer::~PipeServer() {
    Stop();
}

bool PipeServer::Start(const std::wstring& pipe_name) {
    if (running_.load()) {
        return true;
    }

    pipe_name_ = pipe_name;
    stop_event_ = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!stop_event_) {
        Log("[pipe] CreateEvent failed (%lu)", GetLastError());
        return false;
    }

    running_.store(true);
    try {
        accept_thread_ = std::thread(&PipeServer::AcceptLoop, this);
    } catch (...) {
        running_.store(false);
        CloseHandle(stop_event_);
        stop_event_ = nullptr;
        return false;
    }

    Log("[pipe] named pipe server started");
    return true;
}

void PipeServer::Stop() {
    if (!running_.exchange(false)) {
        return;
    }

    if (stop_event_) {
        SetEvent(stop_event_);
    }

    // Unblock the pending ConnectNamedPipe() by connecting to our own pipe.
    HANDLE wake = CreateFileW(pipe_name_.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr,
                              OPEN_EXISTING, 0, nullptr);
    if (wake != INVALID_HANDLE_VALUE) {
        CloseHandle(wake);
    }

    if (accept_thread_.joinable()) {
        accept_thread_.join();
    }

    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        for (HANDLE client : clients_) {
            CloseHandle(client);
        }
        clients_.clear();
    }

    if (stop_event_) {
        CloseHandle(stop_event_);
        stop_event_ = nullptr;
    }

    Log("[pipe] named pipe server stopped");
}

void PipeServer::AcceptLoop() {
    while (WaitForSingleObject(stop_event_, 0) != WAIT_OBJECT_0) {
        HANDLE pipe = CreateNamedPipeW(pipe_name_.c_str(), PIPE_ACCESS_DUPLEX,
                                       PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
                                       PIPE_UNLIMITED_INSTANCES, kPipeBufferSize, kPipeBufferSize,
                                       0, nullptr);
        if (pipe == INVALID_HANDLE_VALUE) {
            Log("[pipe] CreateNamedPipe failed (%lu)", GetLastError());
            Sleep(500);
            continue;
        }

        if (!ConnectNamedPipe(pipe, nullptr)) {
            const DWORD error = GetLastError();
            if (error != ERROR_PIPE_CONNECTED) {
                CloseHandle(pipe);
                if (error == ERROR_NO_DATA || error == ERROR_BROKEN_PIPE) {
                    Sleep(50);
                }
                continue;
            }
        }

        if (WaitForSingleObject(stop_event_, 0) == WAIT_OBJECT_0) {
            CloseHandle(pipe);
            break;
        }

        AddClient(pipe);
    }
}

void PipeServer::AddClient(HANDLE pipe) {
    std::function<std::string()> provider;
    {
        std::lock_guard<std::mutex> lock(snapshot_mutex_);
        provider = initial_snapshot_;
    }

    if (provider) {
        const std::string snapshot = provider();
        if (!snapshot.empty()) {
            WriteLine(pipe, snapshot);
        }
    }

    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        clients_.push_back(pipe);
    }

    Log("[pipe] client connected");
}

void PipeServer::Broadcast(const std::string& payload) {
    if (!running_.load()) {
        return;
    }

    std::vector<HANDLE> dead;
    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        for (auto it = clients_.begin(); it != clients_.end();) {
            if (WriteLine(*it, payload)) {
                ++it;
            } else {
                dead.push_back(*it);
                it = clients_.erase(it);
            }
        }
    }

    for (HANDLE client : dead) {
        CloseHandle(client);
        Log("[pipe] client disconnected");
    }
}

void PipeServer::SetInitialSnapshot(std::function<std::string()> provider) {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    initial_snapshot_ = std::move(provider);
}

std::size_t PipeServer::ClientCount() {
    std::lock_guard<std::mutex> lock(clients_mutex_);
    return clients_.size();
}

}  // namespace chunirpc
