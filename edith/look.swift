// 카메라 사진에서 가장 크게 보이는 얼굴을 찾아 진행자에게 방향만 알린다. 맥에 든 Vision 만 쓴다.
// 누구인지 알아보지 않고, 사진을 저장하거나 밖으로 보내지 않는다.
//
// 켜기: ./edith/look.sh        먼저 대시보드(8000)에 카메라 사진이 들어오고, 진행자(8090)가 켜져 있어야 한다
// 카메라는 더미 뒤에서 더미와 같은 쪽을 본다고 본다. 더미 얼굴이 사진 어디쯤 있는지는 --cx, --cy (0~1)
import Foundation
import ImageIO
import Vision

func option(_ name: String, _ fallback: String) -> String {
    let a = CommandLine.arguments
    guard let i = a.firstIndex(of: name), i + 1 < a.count else { return fallback }
    return a[i + 1]
}
let camera = URL(string: option("--camera", "http://127.0.0.1:8000/api/camera/latest"))!
let edith = URL(string: option("--edith", "http://127.0.0.1:8090") + "/look")!
let cx = Double(option("--cx", "0.9"))!, cy = Double(option("--cy", "0.32"))!
let file = option("--file", "")  // 시험용: 카메라 대신 사진 한 장

func fetch(_ r: URLRequest) -> (Int, Data?) {
    let done = DispatchSemaphore(value: 0)
    var out: (Int, Data?) = (0, nil)
    URLSession.shared.dataTask(with: r) { d, h, _ in
        out = ((h as? HTTPURLResponse)?.statusCode ?? 0, d)
        done.signal()
    }.resume()
    done.wait()
    return out
}

// 휴대폰을 어떻게 눕혀도 찾도록, 마지막으로 얼굴이 보인 방향부터 본다
var turns: [CGImagePropertyOrientation] = [.right, .up, .left, .down]
var last: CGRect?
func find(_ jpeg: Data, _ all: Bool) -> CGRect? {
    guard let s = CGImageSourceCreateWithData(jpeg as CFData, nil), let image = CGImageSourceCreateImageAtIndex(s, 0, nil) else { return nil }
    for t in all ? turns : [turns[0]] {
        let ask = VNDetectFaceRectanglesRequest()
        try? VNImageRequestHandler(cgImage: image, orientation: t).perform([ask])
        let faces = (ask.results ?? []).filter { $0.confidence > 0.5 && abs($0.roll?.doubleValue ?? 0) < 0.9 }.map { $0.boundingBox }
        // 보던 사람을 계속 본다. 훨씬 크게 보이는 사람이 나타났을 때만 옮긴다
        let best = faces.max { a, b in score(a) < score(b) }
        if let best = best {
            turns.removeAll { $0 == t }
            turns.insert(t, at: 0)
            return best
        }
    }
    return nil
}
func score(_ f: CGRect) -> Double {
    guard let l = last else { return Double(f.width) }
    let near = hypot(f.midX - l.midX, f.midY - l.midY) < 0.15
    return Double(f.width) * (near ? 1.5 : 1)
}

var seen = Date.distantPast, shown = false, tick = 0
var get = URLRequest(url: camera, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 3)
while true {
    let began = Date()
    tick += 1
    let (code, data) = file.isEmpty ? fetch(get) : (200, FileManager.default.contents(atPath: file))
    let face = code == 200 ? data.flatMap { find($0, last == nil && tick % 4 == 0) } : nil
    if let f = face { last = f; seen = began } else if began.timeIntervalSince(seen) > 0.7 { last = nil }
    var body = "{\"x\":null}"
    if let f = last {
        // Vision 은 아래가 0 이다. 카메라가 보는 왼쪽은 마주 선 사람에게 화면 오른쪽이다
        let x = max(-1.2, min(1.2, (cx - Double(f.midX)) * 2.0)), y = max(-1.0, min(1.0, ((1 - Double(f.midY)) - cy) * 1.6))
        body = String(format: "{\"x\":%.3f,\"y\":%.3f}", x, y)
    }
    if (last != nil) != shown {
        shown = last != nil
        print(shown ? "얼굴이 보입니다 \(body)" : (code == 200 ? "얼굴이 안 보입니다" : "카메라 사진이 없습니다"))
        fflush(stdout)
    }
    var post = URLRequest(url: edith, timeoutInterval: 2)
    post.httpMethod = "POST"
    post.httpBody = body.data(using: .utf8)
    let (_, reply) = fetch(post)
    let busy = reply.flatMap { String(data: $0, encoding: .utf8) }?.contains("true") ?? false
    Thread.sleep(forTimeInterval: max(0.01, (busy ? 0.1 : 0.4) - Date().timeIntervalSince(began)))  // 부르지 않았을 때는 천천히
}
