import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Suggestions from "./Suggestions";
import LanguageAnalysis from "./LanguageAnalysis";
import CorrectedPreview from "./CorrectedPreview";
import TextType from "./TextType";
import Delete from "./assets/delete.png";
import Copy from "./assets/copy.png";
import Logo from "./assets/logo-no-bg.png";

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
const RETRY_MS = 5000;
const MAX_WORDS = 500;

function App() {
  const [text, setText] = useState("");
  const undoStackRef = useRef([]);
  const redoStackRef = useRef([]);
  const editorRef = useRef(null);
  const textOverlayRef = useRef(null);
  const mobileMenuRef = useRef(null);
  const wordCount = text.trim() === "" ? 0 : text.trim().split(/\s+/).length;
  const [isOpen, setIsOpen] = useState(false);
  const [flowPage, setFlowPage] = useState("landing");
  const [isAnalysisOpen, setIsAnalysisOpen] = useState(false);
  // The analysis from before the user applied corrections, so it can be replayed from wrong to right.
  const [correction, setCorrection] = useState(null);
  const [analysis, setAnalysis] = useState({
    tokens: [],
    errors: [],
    status: "idle",
    error: "",
  });
  const [retry, setRetry] = useState(0);
  // The misspelled word the user clicked in the editor; its error is the only one shown.
  const [clickedError, setClickedError] = useState(null);
  // Suggestions are computed only for the words the user clicks (finding them is the slow step):
  // {"start:end:text": {status: "loading" | "ready" | "error", suggestions}} for the current text.
  const [suggestionsByError, setSuggestionsByError] = useState({});
  // The full check (every error with its suggestions) behind the sentence analysis, fetched when
  // the analysis is opened: {forText, status, tokens, errors, weights, error}.
  const [fullAnalysis, setFullAnalysis] = useState(null);
  const textRef = useRef(text);
  useEffect(() => {
    textRef.current = text;
  }, [text]);

  // Text sent from outside the page: the browser extension (selection / context menu)
  // or the desktop hotkey helper, which opens the app with #text=<encoded text>.
  useEffect(() => {
    const load = (incoming) => {
      if (!incoming) return;
      setText(incoming);
      setFlowPage("app");
    };
    const hashText = new URLSearchParams(window.location.hash.slice(1)).get("text");
    if (hashText) {
      load(hashText);
      history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    const storage = globalThis.chrome?.storage;
    if (!storage) return;
    const take = async () => {
      const { pendingText } = await storage.local.get("pendingText");
      if (pendingText?.text) {
        await storage.local.remove("pendingText");
        load(pendingText.text);
      }
    };
    take();
    const onChange = (changes, area) => {
      if (area === "local" && changes.pendingText?.newValue) take();
    };
    storage.onChanged.addListener(onChange);
    return () => storage.onChanged.removeListener(onChange);
  }, []);

  useEffect(() => {
    const input = text.trim();
    if (!input) {
      setAnalysis({ tokens: [], errors: [], status: "idle", error: "" });
      return;
    }
    // The system accepts up to MAX_WORDS words (the backend rejects longer text too).
    if (input.split(/\s+/).length > MAX_WORDS) {
      setAnalysis({ tokens: [], errors: [], status: "too_long", error: "" });
      return;
    }

    const controller = new AbortController();
    let retryTimer;
    const timer = setTimeout(async () => {
      // Stay in the error state while retrying so the banner doesn't flicker.
      setAnalysis((current) =>
        current.status === "error" ? current : { ...current, status: "loading", error: "" },
      );
      try {
        // Only find the misspelled words here; suggestions are fetched when a word is clicked.
        const response = await fetch(`${API_URL}/api/detect`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: input }),
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error(`Backend returned ${response.status}`);
        }
        const result = await response.json();
        // The backend reports offsets into the trimmed text; shift them back
        // onto the original text so they line up with the overlay.
        const offset = text.length - text.trimStart().length;
        setAnalysis({
          tokens: result.tokens ?? [],
          errors: (result.errors ?? []).map((error) => ({
            ...error,
            start: error.start + offset,
            end: error.end + offset,
          })),
          status: "ready",
          error: "",
          weights: result.weights,
          checkedText: text,
        });
        setSuggestionsByError({});
      } catch (error) {
        if (error.name !== "AbortError") {
          setAnalysis({
            tokens: [],
            errors: [],
            status: "error",
            error: error.message,
          });
          retryTimer = setTimeout(() => setRetry((count) => count + 1), RETRY_MS);
        }
      }
    }, 700);

    return () => {
      clearTimeout(timer);
      clearTimeout(retryTimer);
      controller.abort();
    };
  }, [text, retry]);

  const textParts =
    text.match(/\s+|[\p{L}\p{M}]+(?:['’][\p{L}\p{M}]+)*|[^\s\p{L}\p{M}]+/gu) ??
    [];
  // Only keep errors whose word is still at the same position, so stale
  // results from before the latest edit don't underline the wrong text.
  const errorsWithSuggestions = analysis.errors.map((error) => {
    const loaded = suggestionsByError[errorKey(error)];
    return { ...error, suggestions: loaded?.suggestions, suggestionStatus: loaded?.status };
  });
  const errorWords = errorsWithSuggestions.filter(
    (error) => text.slice(error.start, error.end) === error.text,
  );
  const activeError = clickedError
    ? errorWords.find(
        (error) => error.start === clickedError.start && error.text === clickedError.text,
      ) ?? null
    : null;

  // The visible text is an overlay drawn over a transparent textarea, so the two must scroll
  // together. Besides the textarea's scroll event, sync after every render: pressing Enter at the
  // bottom scrolls the textarea before the overlay has the new line, and no scroll event follows.
  function syncOverlayScroll() {
    const editor = editorRef.current;
    const overlay = textOverlayRef.current;
    if (editor && overlay) {
      overlay.scrollTop = editor.scrollTop;
      overlay.scrollLeft = editor.scrollLeft;
    }
  }

  useLayoutEffect(syncOverlayScroll);

  function handleEditorClick(event) {
    const { selectionStart, selectionEnd } = event.currentTarget;
    const clicked =
      selectionStart === selectionEnd
        ? errorWords.find((error) => error.start <= selectionStart && selectionStart <= error.end)
        : null;
    setClickedError(clicked ? { start: clicked.start, text: clicked.text } : null);
    if (clicked) requestSuggestions(clicked);
  }

  async function requestSuggestions(error) {
    const key = errorKey(error);
    const loaded = suggestionsByError[key];
    if (loaded && loaded.status !== "error") return;
    const requestText = text;
    // The backend reports and expects offsets into the trimmed text.
    const offset = text.length - text.trimStart().length;
    const store = (entry) => {
      if (textRef.current === requestText) {
        setSuggestionsByError((current) => ({ ...current, [key]: entry }));
      }
    };
    store({ status: "loading" });
    try {
      const response = await fetch(`${API_URL}/api/suggest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: requestText.trim(),
          start: error.start - offset,
          end: error.end - offset,
        }),
      });
      if (!response.ok) throw new Error(`Backend returned ${response.status}`);
      const result = await response.json();
      store({ status: "ready", suggestions: result.suggestions ?? [] });
    } catch {
      store({ status: "error" });
    }
  }

  async function openAnalysis() {
    setIsAnalysisOpen(true);
    // After corrections, the analysis replays the original text from wrong to right.
    const target = replay ? replay.originalText : text;
    if (fullAnalysis?.forText === target && fullAnalysis.status === "ready") return;
    const input = target.trim();
    if (!input) {
      setFullAnalysis({ forText: target, status: "idle", tokens: [], errors: [] });
      return;
    }
    if (input.split(/s+/).length > MAX_WORDS) {
      setFullAnalysis({ forText: target, status: "too_long", tokens: [], errors: [] });
      return;
    }
    setFullAnalysis({ forText: target, status: "loading", tokens: [], errors: [] });
    try {
      const response = await fetch(`${API_URL}/api/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: input }),
      });
      if (!response.ok) throw new Error(`Backend returned ${response.status}`);
      const result = await response.json();
      const offset = target.length - target.trimStart().length;
      setFullAnalysis((current) =>
        current?.forText === target
          ? {
              forText: target,
              status: "ready",
              tokens: result.tokens ?? [],
              errors: (result.errors ?? []).map((error) => ({
                ...error,
                start: error.start + offset,
                end: error.end + offset,
              })),
              weights: result.weights,
            }
          : current,
      );
    } catch (error) {
      setFullAnalysis((current) =>
        current?.forText === target
          ? { forText: target, status: "error", tokens: [], errors: [], error: error.message }
          : current,
      );
    }
  }
  const replay =
    correction && correction.correctedText === text ? correction : null;
  const overlayParts = [];
  // Words are counted like the word counter and the backend count them: runs of characters
  // between whitespace, so "nag-submit" is one word, not "nag" + "submit".
  let wordIndex = -1;
  let inWord = false;
  let partStart = 0;
  for (const part of textParts) {
    const isSpace = /^\s+$/u.test(part);
    const isWord = /[\p{L}\p{M}]/u.test(part);
    const partEnd = partStart + part.length;
    if (isSpace) {
      inWord = false;
    } else if (!inWord) {
      inWord = true;
      wordIndex += 1;
    }
    overlayParts.push({
      part,
      isWord,
      wordIndex: isSpace ? -1 : wordIndex,
      // The flagged word this part belongs to: its letters, and the hyphens and spaces inside it
      // ("nag-dowload", "pang templacte"), so each error gets one unbroken underline.
      errorIndex: errorWords.findIndex((error) =>
        isWord
          ? error.start < partEnd && error.end > partStart
          : error.start < partStart && partEnd < error.end,
      ),
    });
    partStart = partEnd;
  }
  // Consecutive parts of the same error are drawn inside one underlined span.
  const overlayGroups = [];
  overlayParts.forEach((item, index) => {
    const last = overlayGroups.at(-1);
    if (item.errorIndex >= 0 && last && last.errorIndex === item.errorIndex) {
      last.items.push({ ...item, index });
    } else {
      overlayGroups.push({ errorIndex: item.errorIndex, items: [{ ...item, index }] });
    }
  });

  useEffect(() => {
    const revealItems = document.querySelectorAll(".scroll-reveal");
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12 },
    );

    revealItems.forEach((item) => observer.observe(item));

    return () => observer.disconnect();
  }, [flowPage]);

  useEffect(() => {
    function handleOutsideClick(event) {
      if (
        mobileMenuRef.current &&
        !mobileMenuRef.current.contains(event.target)
      ) {
        setIsOpen(false);
      }
    }

    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  function handleClear() {
    updateText("");
  }

  function updateText(nextText) {
    if (nextText === text) return;
    undoStackRef.current.push(text);
    redoStackRef.current = [];
    setText(nextText);
  }

  function handleApply(error, word) {
    const nextText = text.slice(0, error.start) + word + text.slice(error.end);
    const continuing =
      replay &&
      replay.errors.some(
        (earlier) => earlier.index === error.index && earlier.text === error.text,
      );
    const tokens = continuing ? replay.tokens : analysis.tokens;
    const delta = word.length - (error.end - error.start);
    // Earlier corrections to the right of this one move by the change in length.
    const earlierEdits = (continuing ? replay.edits : []).map((edit) =>
      edit.start > error.start
        ? { ...edit, start: edit.start + delta, end: edit.end + delta }
        : edit,
    );
    setCorrection({
      tokens,
      errors: continuing ? replay.errors : errorsWithSuggestions,
      originalText: continuing ? replay.originalText : text,
      weights: continuing ? replay.weights : analysis.weights,
      applied: { ...(continuing ? replay.applied : {}), [error.index]: word },
      edits: [
        ...earlierEdits,
        {
          index: error.index,
          original: error.text,
          word,
          start: error.start,
          end: error.start + word.length,
          reasons: error.reasons,
          token: tokens.find((token) => token.index === error.index),
        },
      ],
      correctedText: nextText,
    });
    setClickedError(null);
    // Keep the other underlines in place (moved by the change in length) until the corrected text
    // is checked again, so the next error can be clicked right away.
    setAnalysis((current) => ({
      ...current,
      errors: current.errors
        .filter((other) => other.end <= error.start || other.start >= error.end)
        .map((other) =>
          other.start >= error.end ? { ...other, start: other.start + delta, end: other.end + delta } : other,
        ),
    }));
    updateText(nextText);
  }

  function handleUndo() {
    if (undoStackRef.current.length === 0) return;
    redoStackRef.current.push(text);
    setText(undoStackRef.current.pop());
  }

  function handleRedo() {
    if (redoStackRef.current.length === 0) return;
    undoStackRef.current.push(text);
    setText(redoStackRef.current.pop());
  }

  async function handleCopy() {
    try {
      const selectionStart = editorRef.current?.selectionStart ?? 0;
      const selectionEnd = editorRef.current?.selectionEnd ?? 0;
      const selectedText = text.slice(selectionStart, selectionEnd);
      await navigator.clipboard.writeText(selectedText || text);
    } catch {
      // Clipboard access may be unavailable outside a secure browser context.
    }
  }

  async function handlePaste() {
    try {
      const clipboardText = await navigator.clipboard.readText();
      if (!clipboardText) return;
      const selectionStart = editorRef.current?.selectionStart ?? text.length;
      const selectionEnd = editorRef.current?.selectionEnd ?? text.length;
      updateText(
        text.slice(0, selectionStart) +
          clipboardText +
          text.slice(selectionEnd),
      );
      requestAnimationFrame(() => {
        editorRef.current?.focus();
        editorRef.current?.setSelectionRange(
          selectionStart + clipboardText.length,
          selectionStart + clipboardText.length,
        );
      });
    } catch {
      // Clipboard access may be unavailable outside a secure browser context.
    }
  }

  function handleAbout() {
    setFlowPage("landing");
    requestAnimationFrame(() => {
      document
        .getElementById("about-ca-spell")
        ?.scrollIntoView({ behavior: "smooth" });
    });
  }

  if (flowPage === "landing") {
    return <LandingPage onGetStarted={() => setFlowPage("app")} />;
  }

  return (
    <div>
      <nav className="relative z-0 bg-linear-to-r from-[#f6f0ed] via-[#eadfe3] to-[#dfe0eb] px-3 py-2 shadow-sm lg:px-5 lg:py-2">
        <div className="flex items-center justify-between ">
          <div className="flex min-w-0 items-center">
            <img
              src={Logo}
              alt="CA Spell logo"
              className="h-12 w-auto max-w-[170px] object-contain drop-shadow-[0_2px_6px_rgba(56,36,95,0.08)] sm:h-11 lg:h-12 lg:max-w-[220px]"
            />
          </div>
          <button
            type="button"
            onClick={() => setFlowPage("landing")}
            className="border-b border-[#74191d] px-1 py-1 font-primary text-m font-medium text-[#54151a] transition-colors hover:text-[#8c1d35] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#74191d]"
          >
            Home
          </button>
          {/* <ul className="hidden items-center gap-7 font-primary text-base font-medium text-[#252545] md:flex lg:gap-4 lg:text-xl">
            <li>
              <button
                type="button"
                onClick={() => setFlowPage("app")}
                className="border-b-2 border-[#252545] px-4 py-1 transition-colors duration-200 hover:border-[#252545]"
              >
                Home
              </button>
            </li>
            <li>
              <button
                type="button"
                onClick={handleAbout}
                className="border-b-2 border-transparent px-4 py-1 transition-colors duration-200 hover:border-[#252545]"
              >
                About
              </button>
            </li>
          </ul> */}

          {/* <div className="md:hidden">
            <button
              onMouseDown={(event) => event.stopPropagation()}
              onClick={() => setIsOpen(!isOpen)}
              className="text-[#252545] transition-colors hover:text-[#8c1d35] focus:outline-none"
              aria-label="Toggle Menu"
            >
              {isOpen ? (
                <svg
                  className="h-7 w-7 transition-transform duration-300"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth="2"
                    d="M6 18L18 6M6 6l12 12"
                  />
                </svg>
              ) : (
                <svg
                  className="h-7 w-7 transition-transform duration-300"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth="2"
                    d="M4 6h16M4 12h16M4 18h16"
                  />
                </svg>
              )}
            </button>
          </div> */}

          <ul
            ref={mobileMenuRef}
            className={`absolute left-0 top-0 z-30 flex w-full flex-col items-center overflow-hidden border-t border-[#cbbbc3] bg-[#ffffff] text-[#252545] shadow-lg transition-all duration-300 ease-out md:hidden ${
              isOpen
                ? "pointer-events-auto max-h-60 space-y-4 py-6 opacity-100"
                : "pointer-events-none max-h-0 space-y-0 py-0 opacity-0"
            }`}
          >
            <li>
              <a
                href="#home"
                onClick={(event) => {
                  event.preventDefault();
                  setFlowPage("app");
                  setIsOpen(false);
                }}
                className="border-b-2 border-transparent pb-1 transition-colors duration-200 hover:border-[#8c1d35] hover:text-[#8c1d35]"
              >
                Home
              </a>
            </li>
            <li>
              <a
                href="#about"
                onClick={(event) => {
                  event.preventDefault();
                  handleAbout();
                  setIsOpen(false);
                }}
                className="border-b-2 border-transparent pb-1 transition-colors duration-200 hover:border-[#8c1d35] hover:text-[#8c1d35]"
              >
                About
              </a>
            </li>
          </ul>
        </div>
      </nav>

      <main className="page-enter px-4">
        {analysis.status === "error" && (
          <div
            role="alert"
            className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
          >
            <p className="font-semibold">Ca-Spell can't reach its backend at {API_URL}.</p>
            <p>
              Start it with <code className="rounded bg-amber-100 px-1">npm run backend</code> (or{" "}
              <code className="rounded bg-amber-100 px-1">npm run dev:all</code> to start everything) and wait for
              "Application startup complete"; the first start downloads a language model and takes a while. This
              page keeps retrying. ({analysis.error})
            </p>
          </div>
        )}
        <section className="scroll-reveal flex min-h-[calc(100dvh-5rem)] flex-col gap-4 py-4">
          <div className="grid flex-1 grid-cols-1 gap-4 lg:min-h-0 lg:grid-cols-4">
            <div className="col-span-1 flex min-h-[55vh] flex-col border-gray shadow-md transition duration-300 hover:shadow-xl focus:outline-none lg:col-span-3 lg:min-h-0">
              <div className="flex flex-row p-3 bg-[#800000] justify-between text-white">
                <h2 className="min-w-0 truncate text-base font-bold sm:text-lg lg:text-2xl">
                  Original Text
                </h2>
                <div className="flex shrink-0 flex-row gap-1 sm:gap-2">
                  <button
                    type="button"
                    onClick={handleUndo}
                    disabled={undoStackRef.current.length === 0}
                    aria-label="Undo"
                    title="Undo"
                    className="grid h-7 w-7 place-items-center rounded bg-white text-lg text-black transition hover:scale-105 hover:text-[#800000] hover:shadow-md active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:scale-100 disabled:hover:shadow-none sm:h-8 sm:w-8 sm:text-xl"
                  >
                    <span aria-hidden="true">↶</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleRedo}
                    disabled={redoStackRef.current.length === 0}
                    aria-label="Redo"
                    title="Redo"
                    className="grid h-7 w-7 place-items-center rounded bg-white text-lg text-black transition hover:scale-105 hover:text-[#800000] hover:shadow-md active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:scale-100 disabled:hover:shadow-none sm:h-8 sm:w-8 sm:text-xl"
                  >
                    <span aria-hidden="true">↷</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleCopy}
                    aria-label="Copy text"
                    title="Copy text"
                    className="grid h-7 w-7 place-items-center rounded bg-white transition hover:scale-105 hover:shadow-md active:scale-95 sm:h-8 sm:w-8"
                  >
                    <img src={Copy} alt="" className="h-5 w-5" />
                  </button>
                  <button
                    type="button"
                    onClick={handlePaste}
                    aria-label="Paste text"
                    title="Paste text"
                    className="grid h-7 w-7 place-items-center rounded bg-white text-base text-black transition hover:scale-105 hover:text-[#800000] hover:shadow-md active:scale-95 sm:h-8 sm:w-8 sm:text-lg"
                  >
                    <span aria-hidden="true">▤</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleClear}
                    aria-label="Clear text"
                    title="Clear text"
                    className="grid h-7 w-7 place-items-center rounded bg-white transition hover:scale-105 hover:shadow-md active:scale-95 sm:h-8 sm:w-8"
                  >
                    <img src={Delete} alt="" className="h-5 w-5" />
                  </button>
                </div>
              </div>

              <div className="relative flex-1">
                <div
                  ref={textOverlayRef}
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 z-20 overflow-hidden whitespace-pre-wrap wrap-break-word rounded-b border border-transparent p-4 text-left text-transparent leading-10 lg:text-2xl [scrollbar-gutter:stable]"
                  style={{ lineHeight: "2.5rem" }}
                >
                  {overlayGroups.map((group) => {
                    const parts = group.items.map(({ part, wordIndex, index }) => (
                      <span
                        key={`${index}-${part}`}
                        className={`${
                          wordCount > MAX_WORDS && wordIndex >= MAX_WORDS
                            ? "text-gray-400"
                            : "text-black"
                        } leading-10`}
                      >
                        {part}
                      </span>
                    ));
                    return group.errorIndex >= 0 ? (
                      <span key={`error-${group.items[0].index}`} className="error-word">
                        {parts}
                      </span>
                    ) : (
                      parts
                    );
                  })}
                  {/* A textarea counts the empty line after a final line break; a div only does
                      when something follows it, so this keeps both the same height. */}
                  {"​"}
                </div>
                <textarea
                  ref={editorRef}
                  value={text}
                  onChange={(e) => updateText(e.target.value)}
                  onClick={handleEditorClick}
                  onScroll={syncOverlayScroll}
                  aria-label="Enter your text"
                  spellCheck={false}
                  autoCorrect="off"
                  autoCapitalize="off"
                  className="relative z-10 h-full w-full top-0 resize-none rounded-b border border-gray-300 p-4 text-left align-top text-transparent leading-10 caret-[#800000] selection:bg-gray-200 lg:text-2xl focus:border-[#800000] focus:outline-none focus:ring-0 transition duration-300 [scrollbar-gutter:stable]"
                  style={{ lineHeight: "2.5rem" }}
                />
                {text === "" && (
                  <div className="pointer-events-none absolute left-4 top-6 text-gray-400 lg:text-2xl">
                    <TextType
                      text={["Enter your text.", "Paste your Taglish text."]}
                      typingSpeed={60}
                      pauseDuration={1500}
                      showCursor
                      cursorCharacter="_"
                      deletingSpeed={50}
                    />
                  </div>
                )}
              </div>
            </div>
            <div className="col-span-1 min-w-0 border-gray shadow-md transition duration-300 hover:shadow-xl focus:outline-none lg:col-span-1 lg:min-h-0 lg:overflow-y-auto">
              <div className="p-3 bg-[#800000]">
                <h2 className="text-white font-bold text-lg lg:text-2xl">
                  Suggestions
                </h2>
              </div>
              <div className="">
                <div className="col-span-1 p-4 rounded">
                  <Suggestions
                    text={text}
                    errors={errorWords}
                    active={activeError}
                    state={
                      analysis.status === "error"
                        ? "unavailable"
                        : text.trim() && analysis.status !== "too_long" && analysis.checkedText !== text
                          ? "checking"
                          : "ready"
                    }
                    onApply={handleApply}
                    onClose={() => setClickedError(null)}
                    onLoadSuggestions={requestSuggestions}
                    notice={
                      wordCount > MAX_WORDS
                        ? `Not checked: the text has ${wordCount} words and Ca-Spell checks up to ${MAX_WORDS}.`
                        : ""
                    }
                  />
                </div>
              </div>
            </div>
          </div>
          <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
            <div
              className={`text-base ${
                wordCount > MAX_WORDS ? "text-red-600" : "text-slate-700"
              }`}
            >
              Words: <span className="font-semibold">{wordCount}/{MAX_WORDS}</span>
            </div>
            {wordCount > MAX_WORDS && (
              <p role="alert" className="text-sm text-red-600">
                Ca-Spell checks up to {MAX_WORDS} words at a time. Remove {wordCount - MAX_WORDS} word
                {wordCount - MAX_WORDS === 1 ? "" : "s"} (shown in gray) to check this text.
              </p>
            )}
          </div>
        </section>

        <section className="scroll-reveal flex min-h-[calc(100dvh-5rem)] flex-col py-4">
          <div className="grid flex-1 grid-cols-1 gap-4 lg:min-h-0">
            <section className="flex min-h-128 flex-col border border-[#d8cfd1] bg-white shadow-sm transition-shadow hover:shadow-md lg:min-h-0">
              <div className="flex items-center justify-between border-b border-[#e5dcdd] px-4 py-3">
                <h2 className="font-primary text-base font-bold text-[#3c3034] sm:text-lg">
                  Input Preview
                </h2>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
                    {replay ? "Corrected" : "Unprocessed"}
                  </span>
                  <button
                    type="button"
                    onClick={openAnalysis}
                    className="rounded-md bg-[#800000] px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-[#6a0000] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#800000]"
                  >
                    View sentence analysis
                  </button>
                </div>
              </div>
              {replay && (
                <p className="border-b border-[#e5dcdd] bg-emerald-50 px-4 py-2 text-xs text-emerald-900">
                  Corrected words are underlined in green. Hover over one to see the rule and reference used to
                  verify it.
                </p>
              )}
              <pre
                aria-label={replay ? "Input text with corrected words underlined" : "Unprocessed copy of input text"}
                className="m-0 flex-1 overflow-auto whitespace-pre-wrap wrap-break-word bg-white p-4 font-primary text-sm leading-7 text-slate-800 sm:p-5 sm:text-base"
              >
                {text ? (
                  replay ? (
                    <CorrectedPreview text={text} edits={replay.edits} />
                  ) : (
                    text
                  )
                ) : (
                  <span className="font-sans text-slate-400">
                    Your text will appear here.
                  </span>
                )}
              </pre>
            </section>
          </div>
        </section>
      </main>
      {isAnalysisOpen && (
        <LanguageAnalysis
          tokens={fullAnalysis?.tokens ?? []}
          errors={fullAnalysis?.errors ?? []}
          weights={fullAnalysis?.weights}
          applied={replay ? replay.applied : null}
          status={fullAnalysis?.status ?? "loading"}
          error={fullAnalysis?.error}
          onClose={() => setIsAnalysisOpen(false)}
        />
      )}
    </div>
  );
}

// Identifies an error within one detection result.
function errorKey(error) {
  return `${error.start}:${error.end}:${error.text}`;
}

function Brand({ light = false }) {
  return (
    <img
      src={Logo}
      alt="CA Spell logo"
      className={
        light
          ? "h-12 w-auto max-w-[220px] object-contain sm:h-14"
          : "h-12 w-auto max-w-[220px] object-contain drop-shadow-[0_2px_6px_rgba(56,36,95,0.08)] sm:h-14"
      }
    />
  );
}

function LandingPage({ onGetStarted }) {
  return (
    <main className="min-h-screen overflow-hidden bg-[linear-gradient(125deg,#f8f3ef_0%,#eee4e4_56%,#e2e3ed_100%)] text-[#241e28]">
      <header className="mx-auto flex max-w-7xl items-center justify-between px-5 py-5 lg:px-10">
        <Brand />
      </header>

      <section className="mx-auto grid min-h-[calc(100vh-88px)] max-w-7xl items-center gap-12 px-5 pb-16 pt-8 lg:grid-cols-[1.05fr_0.95fr] lg:px-10 lg:pb-24">
        <div className="page-enter max-w-2xl">
          <p className="mb-5 font-primary text-sm font-bold uppercase tracking-[0.18em] text-[#8c1d35]">
            Taglish spelling checker
          </p>
          <h1 className="font-display text-7xl font-extrabold uppercase leading-[0.88] text-[#3b2446] sm:text-8xl lg:text-8xl">
            Write it
            <br />
            the right way.
          </h1>
          <p className="mt-7 max-w-xl font-primary text-lg leading-relaxed text-[#423c43] sm:text-xl">
            Clearer Taglish, without losing your voice. Ca-Spell checks
            code-switched Filipino and English so you can focus on what you want
            to say.
          </p>
          <div className="mt-9 flex flex-wrap items-center gap-x-6 gap-y-4">
            <button
              type="button"
              onClick={onGetStarted}
              className="inline-flex min-h-14 items-center gap-5 bg-[#74191d] px-7 font-primary font-bold text-white shadow-lg transition duration-200 hover:-translate-y-0.5 hover:bg-[#5b1116] hover:shadow-xl"
            >
              Get started <span aria-hidden="true">→</span>
            </button>
            <a
              href="#about-ca-spell"
              className="font-primary font-semibold text-[#3b2446] underline decoration-[#b99ca2] underline-offset-4 hover:text-[#8c1d35] "
            >
              About Ca-Spell
            </a>
          </div>
        </div>

        <div className="page-enter relative mx-auto w-full max-w-xl lg:justify-self-end">
          <div className="absolute -right-8 -top-8 h-28 w-28 border-r-2 border-t-2 border-[#a88891]/60" />
          <div className="relative border border-[#c9b8bb] bg-[#fbfaf9]/90 p-5 shadow-[16px_18px_0_rgba(92,45,53,0.10)] sm:p-7">
            <div className="mb-5 flex items-center justify-between border-b border-[#ded5d4] pb-4">
              <p className="font-primary text-sm font-bold uppercase tracking-[0.14em] text-[#4a3b42]">
                Text check
              </p>
              <span className="inline-flex items-center gap-2 font-primary text-xs font-semibold text-[#536849]">
                <span className="h-2 w-2 rounded-full bg-[#668558]" />
                Ready
              </span>
            </div>
            <p className="min-h-36 font-primary text-lg leading-9 text-[#28232a] sm:text-xl">
              <span className="underline decoration-2 decoration-[#b32835] underline-offset-4">
                Nag submit
              </span>{" "}
              kami bagong assignment sa aming guro.
            </p>
            <div className="mt-5 flex items-center justify-between border-t border-[#ded5d4] pt-4 font-primary text-sm">
              <span className="font-medium text-[#696068]">1 suggestion</span>
              <span className="font-bold text-[#74191d]">Review text →</span>
            </div>
          </div>
          <div className="absolute -bottom-7 -left-7 hidden h-16 w-16 border-b-2 border-l-2 border-[#38245f]/40 sm:block" />
        </div>
      </section>

      <section
        id="about-ca-spell"
        className="scroll-mt-8 border-t border-[#d8c9cb] bg-[#fbfaf8]/80 px-5 py-14 lg:px-10 lg:py-20"
      >
        <div className="mx-auto max-w-7xl">
          <div className="mb-10 border-b border-[#d8c9cb] pb-8">
            <p className="font-primary text-sm font-bold uppercase tracking-[0.18em] text-[#74191d]">
              About CA-SPELL
            </p>
            <h2 className="mt-3 max-w-4xl font-display text-4xl font-extrabold uppercase leading-tight text-[#3b2446] sm:text-5xl lg:text-6xl">
              Smarter spelling support for modern Taglish.
            </h2>
          </div>

          <div className="grid gap-8 lg:grid-cols-[1.2fr_0.8fr] lg:items-start">
            <div className="rounded-3xl border border-[#d9c9cd] bg-white/70 p-6 shadow-[0_18px_40px_rgba(69,34,52,0.06)] backdrop-blur-sm transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_24px_50px_rgba(69,34,52,0.12)] sm:p-8">
              <p className="font-primary text-base leading-8 text-[#4f494e] lg:text-lg">
                CA-SPELL is a web-based, context-aware spell checker designed to
                automatically detect and correct spelling errors in
                code-switched Tagalog-English texts, commonly known as Taglish.
                As Taglish becomes increasingly prevalent in modern Filipino
                digital communication, standard monolingual spell checkers
                struggle to process its hybrid vocabulary and structural
                complexity.
                <span className="mt-4 block font-semibold text-[#3b2446]">
                  CA-SPELL bridges this gap by ensuring clear, consistent, and
                  linguistically informed writing.
                </span>
              </p>
            </div>

            <div className="rounded-3xl border border-[#d9c9cd] bg-[linear-gradient(135deg,#f8f3ef_0%,#efe7ea_100%)] p-6 shadow-[0_18px_40px_rgba(69,34,52,0.06)] transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_24px_50px_rgba(69,34,52,0.12)]">
              <p className="font-primary text-sm font-bold uppercase tracking-[0.14em] text-[#74191d]">
                Why it matters
              </p>
              <ul className="mt-5 space-y-4 font-primary text-[#4e474d]">
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#8c1d35]" />
                  <span>Built for real-world Taglish communication</span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#bd8d46]" />
                  <span>Goes beyond isolated word checks</span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#668558]" />
                  <span>
                    Improves clarity while preserving natural expression
                  </span>
                </li>
              </ul>
            </div>
          </div>

          <div className="mt-10 grid gap-6 lg:grid-cols-3">
            <div className="rounded-2xl border border-[#d9c9cd] bg-[#fffdfd] p-6 shadow-sm transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_18px_36px_rgba(69,34,52,0.1)]">
              <p className="font-primary text-xs font-bold uppercase tracking-[0.16em] text-[#74191d]">
                01 — Advanced Error Detection
              </p>
              <p className="mt-4 font-primary text-base leading-7 text-[#4f494e]">
                Unlike conventional spell checkers that only evaluate words in
                isolation, CA-SPELL assesses whether a word is grammatically and
                syntactically appropriate within its surrounding context.
              </p>
              <ul className="mt-5 space-y-3 font-primary text-sm leading-6 text-[#4e474d]">
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#8c1d35]" />
                  <span>
                    Dictionary Lookup validates tokens against comprehensive
                    English and Tagalog lexical resources.
                  </span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#b88a63]" />
                  <span>
                    Code-Switching and Compound Word Checking analyzes
                    hyphen-based splitting and affix boundaries for complex
                    Taglish forms.
                  </span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#668558]" />
                  <span>
                    Context Compatibility Analysis detects real-word errors by
                    checking whether a word’s linguistic annotations match the
                    sentence’s grammatical requirements.
                  </span>
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#d9c9cd] bg-[#fffdfd] p-6 shadow-sm transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_18px_36px_rgba(69,34,52,0.1)]">
              <p className="font-primary text-xs font-bold uppercase tracking-[0.16em] text-[#74191d]">
                02 — Smart, Context-Based Error Correction
              </p>
              <p className="mt-4 font-primary text-base leading-7 text-[#4f494e]">
                When a misspelled word is detected, CA-SPELL goes beyond simply
                suggesting similar-looking alternatives.
              </p>
              <ul className="mt-5 space-y-3 font-primary text-sm leading-6 text-[#4e474d]">
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#8c1d35]" />
                  <span>
                    Edit Distance Candidate Generation finds structurally
                    similar candidates from both English and Tagalog word lists.
                  </span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#b88a63]" />
                  <span>
                    Context-Based Candidate Ranking temporarily tests each
                    candidate in the sentence and ranks it by how well it fits
                    the overall sentence structure.
                  </span>
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#d9c9cd] bg-[#fffdfd] p-6 shadow-sm transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_18px_36px_rgba(69,34,52,0.1)]">
              <p className="font-primary text-xs font-bold uppercase tracking-[0.16em] text-[#74191d]">
                03 — TA-WDCA
              </p>
              <p className="mt-4 font-primary text-base leading-7 text-[#4f494e]">
                The engine powering CA-SPELL is the Taglish-Aware Weighted
                Dependency Compatibility Algorithm (TA-WDCA), which combines
                language-aware syntax analysis with contextual correction.
              </p>
              <ol className="mt-5 space-y-3 font-primary text-sm leading-6 text-[#4e474d]">
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#8c1d35]" />
                  <span>
                    Part-of-Speech (POS) Tagging identifies the expected
                    grammatical role of a word in a sentence.
                  </span>
                </li>
                <li className="flex items-start gap-3">
                  <span className="mt-2 h-2.5 w-2.5 shrink-0 rounded-full bg-[#b88a63]" />
                  <span>
                    Universal Dependencies (UD) examines syntactic relationships
                    to determine whether a candidate fits the sentence
                    structure.
                  </span>
                </li>
              </ol>
            </div>
          </div>

          <div className="mt-10 rounded-3xl border border-[#d9c9cd] bg-[linear-gradient(135deg,#f8f3ef_0%,#efe7ea_100%)] p-6 shadow-[0_18px_40px_rgba(69,34,52,0.06)] transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:shadow-[0_24px_50px_rgba(69,34,52,0.12)] sm:p-8">
            <p className="font-primary text-sm font-bold uppercase tracking-[0.16em] text-[#74191d]">
              3. Our Core Treatment
            </p>
            <h3 className="mt-3 font-display text-3xl font-extrabold uppercase leading-tight text-[#3b2446] sm:text-4xl">
              Taglish-Aware Weighted Dependency Compatibility Algorithm
              (TA-WDCA)
            </h3>
            <p className="mt-4 max-w-4xl font-primary text-base leading-8 text-[#4f494e] lg:text-lg">
              Our novel algorithm is the brain of the system:
              <strong className="font-semibold text-[#3b2446]">
                {" "}
                TA-WDCA (Taglish-Aware Weighted Dependency Compatibility
                Algorithm){" "}
              </strong>
              . It uses{" "}
              <strong className="font-semibold text-[#3b2446]">
                Part-of-Speech (POS) Tagging
              </strong>{" "}
              and{" "}
              <strong className="font-semibold text-[#3b2446]">
                Universal Dependencies (UD)
              </strong>{" "}
              to analyze the syntactic relationships between words and their
              surrounding sentence structure.
            </p>

            <div className="mt-8 grid gap-5 lg:grid-cols-3">
              <div className="rounded-2xl border border-[#d9c9cd] bg-white/70 p-5 transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:bg-white hover:shadow-[0_16px_30px_rgba(69,34,52,0.1)]">
                <p className="font-primary text-base font-bold text-[#3b2446]">
                  Dependency Neighborhood Analysis (DNA)
                </p>
                <p className="mt-3 font-primary text-sm leading-6 text-[#4f494e]">
                  Checks whether the suggested word maintains the correct
                  syntactic role—head, relation, and neighbors—within its local
                  sentence structure.
                </p>
              </div>

              <div className="rounded-2xl border border-[#d9c9cd] bg-white/70 p-5 transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:bg-white hover:shadow-[0_16px_30px_rgba(69,34,52,0.1)]">
                <p className="font-primary text-base font-bold text-[#3b2446]">
                  Cross-Language Dependency Compatibility (CLDC)
                </p>
                <p className="mt-3 font-primary text-sm leading-6 text-[#4f494e]">
                  Validates head-dependent relationships across different
                  languages. For example, it recognizes that an English noun can
                  correctly function as the object of a Tagalog verb.
                </p>
              </div>

              <div className="rounded-2xl border border-[#d9c9cd] bg-white/70 p-5 transition-all duration-300 ease-out hover:-translate-y-1 hover:border-[#b9a1aa] hover:bg-white hover:shadow-[0_16px_30px_rgba(69,34,52,0.1)]">
                <p className="font-primary text-base font-bold text-[#3b2446]">
                  Dependency Compatibility Score (DCS)
                </p>
                <p className="mt-3 font-primary text-sm leading-6 text-[#4f494e]">
                  The final mathematical score that combines DNA and CLDC
                  evaluations to guarantee that the highest-ranked correction
                  logically and grammatically fits the Taglish sentence
                  structure.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}

export default App;
