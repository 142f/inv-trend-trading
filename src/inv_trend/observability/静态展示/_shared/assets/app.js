/*
 * Station runtime: router, store, data access, theme and chart facade.
 * Zero dependencies beyond the locally vendored Apache-2.0 ECharts.
 * No animations are introduced, so screenshots stay deterministic.
 */
(function (global) {
  "use strict";

  var App = {};

  /* ---------- data access: inline snapshot first, fetch hook for later ---------- */
  App.data = (function () {
    var cache = null;
    function inline() {
      if (cache) return cache;
      var node = document.getElementById("app-data");
      if (!node) return null;
      try {
        cache = JSON.parse(node.textContent || "{}");
      } catch (error) {
        cache = null;
      }
      return cache;
    }
    return {
      snapshot: inline,
      get: function (path, fallback) {
        var value = inline();
        var parts = String(path).split(".");
        for (var i = 0; i < parts.length; i += 1) {
          if (!value || typeof value !== "object") return fallback;
          value = value[parts[i]];
        }
        return value === undefined ? fallback : value;
      },
      /* Reserved for a future read-only HTTP gateway; never called by skeleton pages. */
      fetch: function (url) {
        return global.fetch(url).then(function (response) {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.json();
        });
      }
    };
  })();

  /* ---------- reactive store: localStorage-backed, no framework ---------- */
  App.store = (function () {
    var listeners = [];
    var state = {};
    function key(name) { return "station:" + name; }
    function load(name, initial) {
      try {
        var raw = global.localStorage.getItem(key(name));
        state[name] = raw ? JSON.parse(raw) : initial;
      } catch (error) {
        state[name] = initial;
      }
      return state[name];
    }
    function set(name, value) {
      state[name] = value;
      try { global.localStorage.setItem(key(name), JSON.stringify(value)); } catch (error) {}
      listeners.forEach(function (fn) { fn(name, value); });
    }
    return {
      load: load,
      get: function (name) { return state[name]; },
      set: set,
      subscribe: function (fn) { listeners.push(fn); return function () {
        var index = listeners.indexOf(fn);
        if (index >= 0) listeners.splice(index, 1);
      }; }
    };
  })();

  /* ---------- theme: explicit choice wins, then OS preference ---------- */
  App.theme = (function () {
    var root = document.documentElement;
    function apply(theme) {
      root.setAttribute("data-theme", theme);
      var button = document.querySelector("[data-theme-toggle]");
      if (button) {
        button.setAttribute("aria-label", theme === "dark" ? "切换到浅色" : "切换到深色");
        button.textContent = theme === "dark" ? "浅色" : "深色";
      }
      App.store.set("theme", theme);
      if (global.echarts) {
        Array.prototype.forEach.call(document.querySelectorAll("[data-chart]"), function (node) {
          var chart = global.echarts.getInstanceByDom(node);
          if (!chart) return;
          var option = chart.getOption();
          option.backgroundColor = "transparent";
          option.textStyle = { color: theme === "dark" ? "#e2e8f0" : "#0f172a" };
          chart.setOption(option);
        });
      }
    }
    function init() {
      var saved = App.store.load("theme", null);
      var preferred = saved || (
        global.matchMedia && global.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"
      );
      apply(preferred === "dark" ? "dark" : "light");
      var button = document.querySelector("[data-theme-toggle]");
      if (button) button.addEventListener("click", function () {
        apply(root.getAttribute("data-theme") === "dark" ? "light" : "dark");
      });
    }
    return { init: init, apply: apply };
  })();

  /* ---------- hash router: declarative, single source in data-routes ---------- */
  App.router = (function () {
    var routes = {};
    var outlet = null;
    function parse() {
      var raw = (global.location.hash || "#/").replace(/^#\/?/, "");
      var parts = raw.split("/");
      return { name: parts[0] || "overview", param: parts[1] || "" };
    }
    function resolve() {
      var route = parse();
      var handler = routes[route.name];
      if (!outlet) return;
      if (!handler) {
        outlet.textContent = "未注册的路由：" + route.name;
        return;
      }
      handler(route.param, outlet);
      Array.prototype.forEach.call(document.querySelectorAll("[data-route]"), function (node) {
        var active = node.getAttribute("data-route") === route.name;
        if (active) node.setAttribute("aria-current", "page");
        else node.removeAttribute("aria-current");
      });
    }
    return {
      register: function (name, handler) { routes[name] = handler; },
      routes: function () { return Object.keys(routes); },
      start: function (node) {
        outlet = node;
        global.addEventListener("hashchange", resolve);
        resolve();
      },
      go: function (name, param) {
        global.location.hash = "#/" + name + (param ? "/" + param : "");
      },
      resolve: resolve
    };
  })();

  /* ---------- chart facade: ECharts with theme-aware defaults ---------- */
  App.chart = function (node, option) {
    if (!global.echarts || !node) return null;
    var chart = global.echarts.getInstanceByDom(node) || global.echarts.init(node);
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    var themed = Object.assign({}, option, {
      backgroundColor: "transparent",
      textStyle: Object.assign({ color: dark ? "#e2e8f0" : "#0f172a" }, option.textStyle || {})
    });
    chart.setOption(themed, true);
    return chart;
  };

  /* ---------- freshness helper: shared label for the data stamp ---------- */
  App.freshness = function (cutoff, now) {
    if (!cutoff) return { stale: true, text: "数据截止未知" };
    var stamp = Date.parse(cutoff);
    if (isNaN(stamp)) return { stale: true, text: "数据截止格式异常" };
    var days = Math.floor(((now ? Date.parse(now) : Date.now()) - stamp) / 86400000);
    if (!isFinite(days) || days < 0) return { stale: true, text: "数据截止：" + cutoff };
    return { stale: days > 7, text: "数据截止：" + cutoff + (days > 7 ? "（超过 7 天）" : "") };
  };

  global.Station = App;
})(window);
