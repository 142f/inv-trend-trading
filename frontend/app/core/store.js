/** 极简响应式 store：订阅/派发，替代重型状态库，页面间共享单一状态树。 */
export function createStore(initialState = {}) {
  let state = { ...initialState };
  const listeners = new Set();
  return {
    getState: () => state,
    setState(patch) {
      const next = typeof patch === "function" ? patch(state) : patch;
      state = { ...state, ...next };
      for (const listener of listeners) listener(state);
      return state;
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export const appStore = createStore({
  theme: "dark",
  watchlist: [],
  meta: null,
  loading: false,
  error: null,
});
