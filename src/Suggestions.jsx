import { useEffect } from "react";

const reasonLabels = {
  spelling: "Misspelled word",
  hyphenation: "Hyphen placed incorrectly",
  verb_form: "No -ed after nag- or na-",
  spacing: "Taglish compound written as two words",
  phrasal_verb: "Phrasal verb written as one word",
  context: "Verb tense and time word do not agree",
};

function formatScore(value) {
  return (value ?? 0).toFixed(2);
}

// Errors are only shown for the misspelled word the user clicked in the editor (`active`).
// `state` is "checking" while the text has changed since its last check, so a text that has not
// been checked yet is never reported as error-free, and "unavailable" when the backend is down.
export default function Suggestions({
  text = "",
  errors = [],
  active = null,
  state = "ready",
  onApply,
  onClose,
  onLoadSuggestions,
  notice = "",
}) {
  // A clicked word whose suggestions are not loaded (a new check of the text replaced them) loads
  // them again, so the panel never sits empty.
  useEffect(() => {
    if (active && !active.suggestionStatus) onLoadSuggestions?.(active);
  }, [active, onLoadSuggestions]);

  let message = "";
  if (notice) {
    message = notice;
  } else if (state === "unavailable") {
    message = "Ca-Spell can't check the text right now because its backend is not running.";
  } else if (state === "checking" && !active) {
    message = "Checking your text...";
  } else if (errors.length === 0) {
    message = "No errors found. Misspelled words will be underlined as you type.";
  } else if (!active) {
    message = `${errors.length} word${errors.length === 1 ? " is" : "s are"} underlined. Click an underlined word to see its error and suggestions.`;
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition hover:shadow-md">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Spelling review</p>
          <h3 className="text-lg font-bold text-slate-800 lg:text-xl">
            {active ? "Flagged word" : "Suggested corrections"}
          </h3>
        </div>
        {active && (
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close error details"
          >
            <svg
              className="h-6 w-6"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M6 6l12 12M18 6 6 18" />
            </svg>
          </button>
        )}
      </div>

      {message && (
        <p className={`text-sm ${notice || state === "unavailable" ? "text-red-600" : "text-slate-500"}`}>
          {message}
        </p>
      )}

      {active && !notice && (
        <div role="region" aria-live="polite" aria-label={`Error details for ${active.text}`}>
          <div className="mb-3 rounded-md border border-[#d5d5d5] bg-[#f0f0f0] p-3">
            <p className="text-[14px] text-[#4c4c4c]">
              Context:{" "}
              <span className="italic">
                {active.start > 20 ? "..." : ""}
                {text.slice(Math.max(0, active.start - 20), active.start)}
              </span>
              <span className="font-medium text-[#a73030] underline decoration-[#a73030] decoration-2 underline-offset-4">
                {active.text}
              </span>
              <span className="italic">
                {text.slice(active.end, active.end + 20)}
                {active.end + 20 < text.length ? "..." : ""}
              </span>
            </p>
          </div>

          <div className="mb-3">
            <p className="text-[15px] font-bold text-[#a73030]">
              Flagged Word: <span className="font-bold">{active.text}</span>
            </p>
            <p className="text-sm text-slate-600">
              {(active.reasons ?? []).map((reason) => reasonLabels[reason] ?? reason).join(", ")}
            </p>
          </div>

          <div className="space-y-2.5">
            {active.suggestionStatus === "loading" && (
              <p className="animate-pulse rounded-lg border border-[#d7d7d7] bg-[#f5f5f5] px-3 py-2.5 text-sm text-slate-600">
                Finding suggestions...
              </p>
            )}
            {active.suggestionStatus === "error" && (
              <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-700">
                Suggestions could not be loaded. Make sure the backend is running, then click the word again.
              </p>
            )}
            {active.suggestionStatus === "ready" && (active.suggestions ?? []).length === 0 && (
              <p className="rounded-lg border border-[#d7d7d7] bg-[#f5f5f5] px-3 py-2.5 text-sm text-slate-600">
                No replacement words are available for this error.
              </p>
            )}
            {(active.suggestions ?? []).map((item, index) => (
              <div
                key={item.word}
                className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3 py-2.5 ${
                  index === 0 ? "border-[#e8d169] bg-[#f7f1c5]" : "border-[#d7d7d7] bg-[#f5f5f5]"
                }`}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="min-w-[1.5rem] text-sm font-bold text-[#2d2d2d]">{index + 1}</span>
                  <div className="min-w-0">
                    <span className="wrap-break-word text-[16px] font-medium text-[#3a7a43]">{item.word}</span>
                    {item.from_taglish_corpus && (
                      <span
                        className="ml-2 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800"
                        title="The Taglish corpus lists this as the standardized spelling of the flagged word."
                      >
                        Taglish corpus
                      </span>
                    )}
                    <p className="text-xs text-slate-500">
                      EDS {formatScore(item.scores?.edit_distance)} · Sentence fit{" "}
                      {formatScore(item.scores?.dependency_compatibility)}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2.5">
                  <span className="inline-flex min-w-[70px] items-center justify-center rounded-full bg-[#dfe0e2] px-2.5 py-1 text-xs font-medium text-[#444]">
                    Score: {formatScore(item.score)}
                  </span>
                  <button
                    type="button"
                    onClick={() => onApply?.(active, item.word)}
                    className="rounded-md bg-[#d8d8d8] px-3 py-1.5 text-xs font-semibold text-[#2f2f2f] transition hover:bg-[#cfcfcf]"
                  >
                    Apply
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
