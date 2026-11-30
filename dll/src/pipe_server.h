#pragma once

#include <windows.h>

#include <atomic>
#include <cstddef>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace chunirpc {

// Minimal broadcast pipe server: one instance per client, byte mode,
// newline-delimited payloads.
class PipeServer {
public:
    PipeServer() = default;
    ~PipeServer();

    PipeServer(const PipeServer&) = delete;
    PipeServer& operator=(const PipeServer&) = delete;

    bool Start(const std::wstring& pipe_name);
    void Stop();

    // Sends `payload` followed by '\n' to every connected client.
    void Broadcast(const std::string& payload);

    // Snapshot sent to a client the moment it connects.
    void SetInitialSnapshot(std::function<std::string()> provider);

    std::size_t ClientCount();

private:
    void AcceptLoop();
    void AddClient(HANDLE pipe);

    std::wstring pipe_name_;
    HANDLE stop_event_ = nullptr;
    std::thread accept_thread_;
    std::atomic<bool> running_{false};

    std::mutex clients_mutex_;
    std::vector<HANDLE> clients_;

    std::mutex snapshot_mutex_;
    std::function<std::string()> initial_snapshot_;
};

}  // namespace chunirpc
