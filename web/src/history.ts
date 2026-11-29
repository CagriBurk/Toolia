import { useCallback, useReducer, useRef } from "react";

export interface HistoryOptions {
  /** Saklanacak en fazla geri alma adımı (varsayılan: 100). */
  limit?: number;
}

export interface CommitOptions<T> {
  /**
   * Sürekli etkileşimleri (metin yazma, opaklık kaydırıcısı, renk seçici sürüklemesi gibi)
   * tek geri alma adımında birleştirmek için koşul. Bir önceki geçiş ve yeni geçişin ikisi de
   * bu koşulu sağlıyorsa yeni adım açılmaz, mevcut adım güncellenir.
   */
  coalesce?: (prev: T, next: T) => boolean;
}

export interface HistoryState<T> {
  past: T[];
  current: T;
  future: T[];
  coalescable: boolean;
}

export type HistoryAction<T> =
  | { type: "commit"; next: T | ((prev: T) => T); coalesce?: (prev: T, next: T) => boolean; limit: number }
  | { type: "undo" }
  | { type: "redo"; limit: number }
  | { type: "reset"; value: T };

export function createHistoryState<T>(initial: T): HistoryState<T> {
  return { past: [], current: initial, future: [], coalescable: false };
}

function pushBounded<T>(past: T[], item: T, limit: number): T[] {
  const max = Math.max(0, Math.floor(limit));
  if (max === 0) return [];
  const trimmed = max === 1 ? [] : past.slice(-(max - 1));
  return [...trimmed, item];
}

export function historyReducer<T>(state: HistoryState<T>, action: HistoryAction<T>): HistoryState<T> {
  switch (action.type) {
    case "commit": {
      const next =
        typeof action.next === "function" ? (action.next as (prev: T) => T)(state.current) : action.next;
      if (Object.is(next, state.current)) return state;
      const shouldCoalesce =
        Boolean(action.coalesce) &&
        state.coalescable &&
        state.past.length > 0 &&
        action.coalesce!(state.past[state.past.length - 1], state.current) &&
        action.coalesce!(state.current, next);
      if (shouldCoalesce) {
        return {
          past: state.past,
          current: next,
          future: [],
          coalescable: true,
        };
      }
      return {
        past: pushBounded(state.past, state.current, action.limit),
        current: next,
        future: [],
        coalescable: Boolean(action.coalesce),
      };
    }
    case "undo": {
      if (state.past.length === 0) return state;
      const previous = state.past[state.past.length - 1];
      return {
        past: state.past.slice(0, -1),
        current: previous,
        future: [state.current, ...state.future],
        coalescable: false,
      };
    }
    case "redo": {
      if (state.future.length === 0) return state;
      const [next, ...rest] = state.future;
      return {
        past: pushBounded(state.past, state.current, action.limit),
        current: next,
        future: rest,
        coalescable: false,
      };
    }
    case "reset":
      return createHistoryState(action.value);
  }
}

export interface HistoryResult<T> {
  current: T;
  canUndo: boolean;
  canRedo: boolean;
  commit: (nextOrUpdater: T | ((prev: T) => T), options?: CommitOptions<T>) => void;
  undo: () => void;
  redo: () => void;
  reset: (value: T) => void;
}

const DEFAULT_LIMIT = 100;

/** Geri al / ileri al yığını (fonksiyonel güncelleme ve sürekli etkileşim birleştirmeli). */
export function useHistory<T>(initial: T, options?: HistoryOptions): HistoryResult<T> {
  const limit = options?.limit ?? DEFAULT_LIMIT;
  const limitRef = useRef(limit);
  limitRef.current = limit;

  const [state, dispatch] = useReducer(historyReducer<T>, initial, createHistoryState);

  const commit = useCallback((nextOrUpdater: T | ((prev: T) => T), commitOptions?: CommitOptions<T>) => {
    dispatch({
      type: "commit",
      next: nextOrUpdater,
      coalesce: commitOptions?.coalesce,
      limit: limitRef.current,
    });
  }, []);

  const undo = useCallback(() => {
    dispatch({ type: "undo" });
  }, []);

  const redo = useCallback(() => {
    dispatch({ type: "redo", limit: limitRef.current });
  }, []);

  const reset = useCallback((value: T) => {
    dispatch({ type: "reset", value });
  }, []);

  return {
    current: state.current,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    commit,
    undo,
    redo,
    reset,
  };
}
