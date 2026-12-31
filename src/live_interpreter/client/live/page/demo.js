// An invented call, to look at the page without a call: index.html?demo plays it with the events
// and the timing that the app sends. &speed=4 plays faster, &at=95 begins at that second.
"use strict";
(() => {
  const LOST = "Không nghe được tiếng khách từ máy. Đang nghe tạm qua micro.";
  const SLOW = "Máy đang bận nên chữ đến chậm. Lời khách vẫn được giữ, chữ sẽ hiện sau.";
  const OFFLINE = "Không nối được với Claude. Chữ tiếng Anh vẫn chạy.";
  const AGAIN = { button: "Nối lại", action: "reconnect" };

  // Seconds of silence before each line; " | " is where the recognition closes a part
  const them = (wait, en, vi, more) => ({ wait, who: "them", en, vi, ...more });
  const me = (wait, en) => ({ wait, who: "me", en });
  // Seconds after the line before; the call goes on meanwhile
  const say = (after, kind, en, vi, why = "") => ({ after, say: { kind, en, vi, why } });
  const late = (after, kind, en, vi) => ({ after, say: { kind, en, vi, why: "" }, late: true });
  const page = (after, ...events) => ({ after, events });
  const typed = (after, vi, en) => ({ after, typed: { vi, en } });

  const CALL = [
    them(2, "Hi Minh. | Can you hear me okay?", "Chào Minh. | Bạn nghe tôi rõ không?"),
    say(0.3, "question", "Yes, I can hear you well. Thanks for making time today.", "Vâng, tôi nghe rõ. Cảm ơn chị đã dành thời gian hôm nay."),
    me(1.4, "Yes, I can hear you well. Thanks for making time today."),
    them(0.6, "Sure. | So, I read your offer last night, | and I have a few questions before we sign.", "Chắc chắn rồi. | Tối qua tôi đã đọc báo giá của bạn, | và tôi có vài câu hỏi trước khi ký."),
    say(0.9, "follow", "Of course. Which part do you want to start with?", "Tất nhiên. Chị muốn bắt đầu từ phần nào?"),
    me(1.8, "Of course. Which part do you want to start with?"),
    // A question that the notes answer; the first Vietnamese of its last part is a wrong guess
    them(0.7, "First, the timeline. | You wrote six weeks for the first version. | Is that six weeks from today, or from the day we sign?", "Đầu tiên là tiến độ. | Bạn ghi 6 tuần cho bản đầu tiên. | Đó là 6 tuần tính từ hôm nay, hay từ ngày bên tôi ký?", { draft: "Đó có phải là 6 tuần kể" }),
    say(0.2, "question", "It is six weeks from the day we sign the contract.", "Là 6 tuần tính từ ngày ký hợp đồng."),
    me(1.6, "It is six weeks from the day we sign."),
    // Both speak quickly in turn
    them(0.5, "Okay, good.", "Được, tốt."),
    me(0.4, "Yes."),
    them(0.3, "And that includes the repair calendar, right?", "Và trong đó có lịch sửa xe, đúng không?"),
    say(0.2, "question", "Yes, the first version has the product list and the repair calendar.", "Có, bản đầu tiên gồm danh sách sản phẩm và lịch sửa xe."),
    me(0.9, "Yes, the product list and the repair calendar."),
    them(0.3, "Great.", "Tuyệt."),
    me(0.5, "And both work on a phone."),
    them(0.4, "Oh, nice. | Even on old phones?", "Ồ, hay đấy. | Cả trên điện thoại cũ à?"),
    say(0.3, "question", "Yes, it works in any modern browser, also on older phones.", "Có, nó chạy trên mọi trình duyệt hiện đại, kể cả điện thoại đời cũ."),
    me(1.0, "Yes, in any modern browser."),
    // A long story; words that he may say come while she goes on
    them(0.8, "Good. Let me explain how we work today. | We have two shops, one by the river and one near the station. | Every repair is written on a paper card, | and the cards go into a box behind the counter.", "Tốt. Để tôi giải thích cách bên tôi làm việc hiện nay. | Bên tôi có 2 cửa hàng, một cái cạnh sông và một cái gần nhà ga. | Mỗi lần sửa xe đều được ghi lên một tấm thẻ giấy, | và các thẻ được bỏ vào một cái hộp sau quầy."),
    say(0.4, "follow", "I see. How many repairs do you have in a normal week?", "Tôi hiểu. Một tuần bình thường bên chị có bao nhiêu lượt sửa xe?"),
    them(0.5, "When a customer calls to ask if the bike is ready, | somebody has to walk to the box and look for the card. | On Saturdays we get maybe forty calls like that.", "Khi khách gọi hỏi xe đã xong chưa, | phải có người đi tới cái hộp và tìm tấm thẻ. | Thứ Bảy bên tôi nhận khoảng 40 cuộc gọi như vậy."),
    say(0.5, "follow", "Forty calls on one day is a lot. Does one person answer all of them?", "40 cuộc gọi trong một ngày là nhiều. Một người trả lời hết à?"),
    them(0.4, "Last month we lost a card, | and the customer waited two weeks for a bike that was finished on day two. | So what I really want is that the customer gets a message when the bike is ready, | and that my mechanics can see the whole week on one screen.", "Tháng trước bên tôi làm mất một tấm thẻ, | và khách phải đợi 2 tuần cho chiếc xe đã sửa xong chỉ sau 2 ngày. | Nên điều tôi thật sự muốn là khách nhận được tin nhắn khi xe đã xong, | và thợ của tôi xem được cả tuần trên một màn hình."),
    say(0.6, "follow", "I understand. The repair calendar shows the whole week, and I can add a message when a bike is ready.", "Tôi hiểu. Lịch sửa xe hiện cả tuần, và tôi có thể thêm tin nhắn khi xe đã xong."),
    me(1.9, "I understand. The calendar shows the whole week on one screen, and the customer gets a message when the bike is ready."),
    // A price that he must not agree to
    them(0.7, "Perfect. | Now, the price. | Nine thousand five hundred is more than we planned. | Could you do it for eight thousand if we pay everything upfront?", "Hoàn hảo. | Giờ nói về giá. | 9500 là nhiều hơn mức bên tôi dự tính. | Bạn làm với giá 8000 được không, nếu bên tôi trả hết ngay từ đầu?"),
    say(0.3, "risk", "I can't agree to 8,000 right now. Let me check what is possible and come back to you tomorrow.", "Tôi chưa thể đồng ý mức 8000 ngay. Để tôi xem có thể làm gì và trả lời chị ngày mai.", "Thấp hơn giá đã báo"),
    me(2.2, "I can't agree to eight thousand right now. Let me check what is possible, and I will come back to you tomorrow."),
    them(0.6, "Fair enough.", "Cũng hợp lý."),
    // He answers by himself; the answer of the app comes while he speaks, and steps aside
    them(0.9, "By the way, how long have you been doing this kind of work?", "Nhân tiện, bạn làm công việc kiểu này được bao lâu rồi?"),
    me(0.5, "About eight years now, mostly for small shops like yours."),
    late(-2.2, "question", "I have built web apps for eight years, mostly for small businesses.", "Tôi đã làm ứng dụng web 8 năm, chủ yếu cho doanh nghiệp nhỏ."),
    them(0.6, "Good to know.", "Biết vậy thì tốt."),
    // She believes that something is included
    them(0.8, "Tom handles our payments. | He asked me about card payment in the shop. | That is part of the first version, isn't it?", "Tom lo việc thanh toán của bên tôi. | Anh ấy hỏi tôi về việc thanh toán bằng thẻ tại cửa hàng. | Cái đó nằm trong bản đầu tiên, phải không?"),
    say(0.3, "misunderstanding", "Card payment is not in the first version. We can add it later as a second step.", "Thanh toán bằng thẻ không có trong bản đầu tiên. Tôi có thể thêm sau, ở bước thứ hai.", "Khách tưởng đã gồm thanh toán thẻ"),
    me(1.8, "Card payment is not in the first version, but we can add it later as a second step."),
    // The recognition corrects a word, and he types what he wants to say
    them(0.8, "Okay, later is fine. | Can it talk to our cash register? | It's a Square one.", "Được, làm sau cũng được. | Nó có kết nối được với máy tính tiền của bên tôi không? | Đó là máy của Square.", { misheard: ["Square", "squirrel"], draft: "Đó là một con sóc." }),
    say(0.4, "question", "I am not sure yet. Let me check that and come back to you.", "Tôi chưa chắc. Để tôi kiểm tra rồi trả lời chị."),
    typed(1.2, "tôi chưa làm với Square, cần đọc tài liệu, thứ Sáu tôi trả lời", "I have not worked with Square yet. I need to read their documentation, and I will answer on Friday."),
    me(9.4, "I have not worked with Square yet. I need to read their documentation, and I will answer on Friday."),
    them(0.6, "Friday works.", "Thứ Sáu thì được."),
    // The notes say something else
    them(0.9, "And the nine thousand five hundred includes two years of hosting, | that's what you said last time.", "Và mức 9500 đã gồm 2 năm hosting, | lần trước bạn đã nói vậy."),
    say(0.4, "contradiction", "The offer includes one year of hosting, not two.", "Báo giá gồm 1 năm hosting, không phải 2 năm.", "Ghi chú ghi hosting 1 năm"),
    me(1.7, "The offer includes one year of hosting, not two."),
    them(0.7, "Hmm. | Okay, I must have mixed that up.", "Hừm. | Được rồi, chắc tôi nhớ nhầm."),
    them(0.8, "How many people work on this with you?", "Có bao nhiêu người làm việc này cùng bạn?"),
    say(0.3, "question", "I work alone, and a designer joins when we need one.", "Tôi làm một mình, và có một bạn thiết kế tham gia khi cần."),
    me(1.3, "I work alone, and a designer joins when we need one."),
    // The Mac gives no sound: her words come from the microphone, first as his own
    them(1.0, "So about the start date. | We open the second shop on the first of October, | and everything has to be live by then.", "Vậy về ngày bắt đầu. | Bên tôi mở cửa hàng thứ hai vào ngày 1 tháng 10, | và mọi thứ phải chạy được trước lúc đó.", { lost: true }),
    say(0.5, "risk", "I can't promise the first of October before we sign. After signing I can confirm the plan.", "Trước khi ký tôi chưa thể hứa ngày 1 tháng 10. Sau khi ký tôi sẽ xác nhận kế hoạch.", "Chưa ký thì chưa hứa ngày"),
    me(2.0, "I can't promise the first of October before we sign. After signing I can confirm the plan."),
    page(0.5, { k: "alert", text: "" }, { k: "level", them: 0, me: 0, lost: false }),
    // The translation does not answer once
    them(0.9, "Right. That makes sense.", "", { failed: true }),
    page(1.6, { k: "alert", text: OFFLINE }),
    them(0.8, "Can my mechanics use it without training?", "Thợ của tôi dùng được mà không cần đào tạo không?"),
    page(0.6, { k: "alert", text: "" }),
    say(0.1, "question", "Yes, the calendar is simple. I will show them once, in 30 minutes.", "Có, lịch rất đơn giản. Tôi sẽ hướng dẫn họ một lần, trong 30 phút."),
    me(1.4, "Yes, it is simple. I will show them once, in thirty minutes."),
    // The Mac is busy, and her words come late
    page(0.4, { k: "alert", text: SLOW }),
    them(2.2, "Do you offer support after the launch? | Things always break in the first month.", "Bạn có hỗ trợ sau khi ra mắt không? | Tháng đầu tiên lúc nào cũng có trục trặc."),
    page(-1.5, { k: "alert", text: "" }),
    say(0.3, "question", "Yes, the first month of support is included in the price.", "Có, tháng hỗ trợ đầu tiên đã nằm trong giá."),
    me(1.3, "Yes, the first month of support is included."),
    // She leaves for a moment, and he pauses
    them(0.6, "Sorry, one moment. | I have a customer at the counter.", "Xin lỗi, chờ một chút. | Tôi có khách ở quầy."),
    me(0.5, "Sure, no problem."),
    page(1.5, { k: "phase", phase: "paused" }),
    page(8.5, { k: "phase", phase: "on" }),
    them(10.5, "Okay, I'm back. | Where were we?", "Được rồi, tôi quay lại rồi. | Chúng ta nói tới đâu rồi nhỉ?"),
    say(0.3, "question", "We were talking about support after the launch.", "Chúng ta đang nói về việc hỗ trợ sau khi ra mắt."),
    me(1.2, "We were talking about support after the launch."),
    // Nothing fits, so he asks for words
    them(0.6, "Right. | I think that's all from my side for today.", "Đúng rồi. | Tôi nghĩ hôm nay về phía tôi vậy là hết."),
    page(1.6, { k: "say", kind: "wait" }),
    say(3.0, "follow", "Thank you, Karen. I will send you a short summary of this call today.", "Cảm ơn chị Karen. Hôm nay tôi sẽ gửi chị bản tóm tắt ngắn của cuộc gọi."),
    me(4.6, "Thank you, Karen. I will send you a short summary of this call today."),
    them(0.7, "Alright. | So you send me the updated offer by Friday, | and I talk to Tom about the card reader.", "Được rồi. | Vậy bạn gửi tôi báo giá cập nhật trước thứ Sáu, | còn tôi nói chuyện với Tom về máy quẹt thẻ."),
    say(0.4, "follow", "Yes, I will send the updated offer by Friday.", "Vâng, tôi sẽ gửi báo giá cập nhật trước thứ Sáu."),
    me(1.3, "Yes, I will send the updated offer by Friday."),
    them(0.5, "Thanks, Minh. | Talk soon.", "Cảm ơn Minh. | Hẹn sớm nói chuyện lại."),
    say(0.3, "follow", "Thank you, Karen. Have a good day.", "Cảm ơn chị Karen. Chúc chị một ngày tốt lành."),
    me(0.9, "Thank you, Karen. Bye."),
  ];

  const HER_WORD = 0.36, HIS_WORD = 0.4; // seconds for a spoken word
  const STEP = 0.5; // between two versions of a line that is being spoken
  const CLOSED = 0.35; // from the last word to the line with its marks
  const MEANING = 0.7; // a translation takes this long
  const HIS_LINE = 0.9; // his own words come as a whole, after he stopped
  const KEYS = 0.07; // between two letters that he types

  // The call as [second, what happens], and who speaks from when to when. What happens is an
  // event for the page, or `say` (a suggestion), `answered` (he has spoken), `keys` (he types)
  // or `enter` (he sends what he typed).
  function compile(call) {
    const out = [], voices = [];
    let now = 0, id = 0;
    const at = (second, what) => out.push([second, what]);
    for (const step of call) {
      const words = (step.en ?? "").split(" ").length;
      if (step.who === "me") {
        const line = ++id, start = now + step.wait, end = start + words * HIS_WORD;
        voices.push([start, end, "me"]);
        at(end + HIS_LINE, { k: "line", id: line, who: "me", en: step.en, at: Math.round(start * 1000) });
        at(end + HIS_LINE + 1.5, { answered: start });
        now = end;
      } else if (step.who === "them") {
        let second = now + step.wait, known = 0;
        const meanings = step.vi.split(" | "), parts = step.en.split(" | ");
        voices.push([second, second, step.lost ? "mic" : "them"]);
        parts.forEach((part, i) => {
          const start = second, spoken = part.split(" "), end = start + spoken.length * HER_WORD;
          const heard = (step.misheard ? part.replace(...step.misheard) : part).split(" ");
          const event = (line, more) => ({ k: "line", id: line, who: "them", mic: !!step.lost, at: Math.round(start * 1000), ...more });
          const meaning = (line, vi, done) => ({ k: "line", id: line, who: "them", vi, failed: done && !vi, done });
          const line = ++id;
          let shown = 0, asked = 0;
          if (step.lost && i === 0) {
            // Nobody knows yet that the sound is lost: these words look like his own
            known = end + HIS_LINE + 1.2;
            at(end + HIS_LINE, { k: "line", id: line, who: "me", en: part, at: Math.round(start * 1000) });
            at(known, { k: "alert", text: LOST, ...AGAIN });
            at(known, { k: "level", them: 0, me: 0, lost: true });
            at(known, { k: "drop", id: line });
            at(known, event(line, { en: part }));
            at(known + MEANING, meaning(line, meanings[i], true));
          } else {
            for (let t = start + STEP; t < end; t += STEP) {
              const n = Math.floor((t - start) / HER_WORD);
              if (n <= shown || t < known) continue;
              shown = n;
              at(t, event(line, { en: heard.slice(0, n).join(" ").replace(/[.,?!]+$/, "") }));
              if (n - asked < 2 || step.failed) continue;
              const first = !asked && step.draft && i === parts.length - 1;
              asked = n;
              const some = meanings[i].split(" ");
              const vi = first ? step.draft : some.slice(0, Math.ceil((some.length * n) / spoken.length)).join(" ");
              at(t + MEANING, meaning(line, vi.replace(/[.,?!]+$/, ""), false));
            }
            at(end + CLOSED, event(line, { en: part }));
            at(end + CLOSED + MEANING + (step.failed ? 3 : 0), meaning(line, meanings[i] ?? "", true));
          }
          second = end + 0.25;
        });
        voices.at(-1)[1] = now = second - 0.25;
      } else {
        const second = now + step.after;
        for (const event of step.events ?? []) at(second, event);
        if (step.say && step.late) at(second, { say: { k: "beside", ...step.say } });
        else if (step.say) {
          const { vi, why } = step.say;
          at(second, { say: { k: "say", ...step.say, vi: "", why: "" } });
          at(second + 0.4, { k: "meaning", vi, why: "" });
          if (why) at(second + 0.65, { k: "meaning", vi, why });
        }
        if (step.typed) {
          // Control Option E, the letters, Enter, and the answer
          const { vi, en } = step.typed, done = second + 0.6 + vi.length * KEYS;
          at(second, { k: "type" });
          [...vi].forEach((_, n) => at(second + 0.6 + n * KEYS, { keys: vi.slice(0, n + 1) }));
          at(done + 0.3, { enter: true });
          at(done + 0.3, { k: "say", kind: "wait" });
          at(done + 1.7, { say: { k: "say", kind: "typed", en, vi: "", why: "" } });
          at(done + 2.1, { k: "meaning", vi: vi[0].toUpperCase() + vi.slice(1) + ".", why: "" });
        }
      }
    }
    return [out.map(([second, what], n) => [second, n, what]).sort(([a, i], [b, j]) => a - b || i - j), voices];
  }

  const [events, voices] = compile(CALL);
  const options = new URLSearchParams(location.search);
  const speed = Number(options.get("speed")) || 1;
  const field = document.getElementById("typed");
  const said = new Map(); // how many words of each of her lines are on the page
  const turn = new Map(); // her lines since his last words
  let mine = false; // the last words were his
  let clock = 0, next = 0, last = 0, meter = 0, playing = false, paused = false;
  let shown = null; // the suggestion on the page: since when, and how many words she said since
  let scripted = false; // the call itself sends what he typed, and has the answer

  // As the app does: an answer is for all that she said since his last words, and what was shown
  // steps back before the next one comes. An answer that comes too late steps aside.
  function suggest(event) {
    event = { ...event, to: event.kind === "typed" ? "" : [...turn.values()].join(" ") };
    if (event.k === "beside") return show([event]);
    past();
    shown = { at: clock, words: 0, follow: event.kind === "follow" };
    show([event]);
  }
  function past() {
    if (shown) show([{ k: "past" }]);
    shown = null;
  }

  function emit(what) {
    if (what.say) return suggest(what.say);
    if ("keys" in what) return (field.value = what.keys);
    if (what.enter) {
      scripted = true;
      field.form.requestSubmit();
      return (scripted = false);
    }
    if ("answered" in what) return shown && shown.at < what.answered && past();
    show([what]);
    if (what.k !== "line" || what.en === undefined) return;
    if (what.who === "me") return (mine = true);
    if (mine) turn.clear();
    mine = false;
    turn.set(what.id, what.en);
    const now = what.en.split(" ").length, more = now - (said.get(what.id) ?? 0);
    said.set(what.id, now);
    // After eight more words of hers, words that nobody waited for belong to the past
    if (shown?.follow && (shown.words += Math.max(0, more)) >= 8) past();
  }

  function run(until) {
    for (; next < events.length && events[next][0] <= until; next++) {
      clock = events[next][0];
      emit(events[next][2]);
    }
    clock = until;
  }

  function tick() {
    const now = Date.now(), passed = ((now - last) / 1000) * speed;
    last = now;
    if (!playing || paused) return;
    run(clock + passed);
    if (document.body.dataset.phase !== "on" || clock - meter < 0.1) return;
    meter = clock;
    const loud = (who) => (voices.some(([from, to, voice]) => voice === who && from <= clock && clock <= to) ? 0.5 + 0.3 * Math.sin(clock * 9.7) : 0);
    show([{ k: "level", them: loud("them"), me: Math.max(loud("me"), loud("mic")) }]);
  }

  function begin(second = 0) {
    [clock, next, meter, shown, playing, paused, last] = [0, 0, 0, null, true, false, Date.now()];
    said.clear();
    turn.clear();
    mine = false;
    show([{ k: "phase", phase: "on" }]);
    run(second);
    field.value = "";
  }

  const ANSWERS = ["Could you say a little more about that?", "That sounds good to me. What is the next step?"];
  let asked = 0;
  window.demo = (action, extra) => {
    const later = (seconds, what) => setTimeout(what, (seconds * 1000) / speed);
    if (action === "pause" || action === "resume") {
      paused = action === "pause";
      show([{ k: "phase", phase: paused ? "paused" : "on" }]);
    } else if (action === "stop") {
      playing = false;
      show([{ k: "phase", phase: "stopped" }, { k: "ended", summary: "Đây là cuộc gọi mẫu, không có gì được lưu.", saved: false }]);
    } else if (action === "ready") {
      show([{ k: "phase", phase: "ready" }]);
    } else if (action === "start") {
      begin();
    } else if (action === "help" && playing) {
      show([{ k: "say", kind: "wait" }]);
      later(1.2, () => suggest({ k: "say", kind: "follow", en: ANSWERS[asked++ % ANSWERS.length], vi: "Đây là cuộc gọi mẫu, nên câu này có sẵn.", why: "", to: "" }));
    } else if (action === "type" && playing && !scripted) {
      show([{ k: "say", kind: "wait" }]);
      later(1.4, () => suggest({ k: "say", kind: "typed", en: "This is a replay of an invented call.", vi: extra.text, why: "", to: "" }));
    }
  };

  show([{ k: "notes", list: [{ name: "bike-shop", title: "Bike-shop", about: "Karen, Tom" }], chosen: "bike-shop", agreed: true, recipient: "Anthropic" }]);
  begin(Number(options.get("at")) || 0);
  setInterval(tick, 50);
})();
