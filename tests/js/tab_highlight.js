// Runs the real switchTab() from static/js/dashboard/runs.js against a stubbed
// side menu and bottom bar, and prints which buttons end up highlighted.
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const src = fs.readFileSync(path.join(__dirname, '..', '..', 'static', 'js', 'dashboard', 'runs.js'), 'utf8');
const body = src.match(/^ {4}function switchTab\([\s\S]*?^ {4}\}/m)[0];

function highlightedAfter(tab) {
  const item = (bar, name) => {
    const classes = new Set(name === 'home' ? ['active'] : []);
    return { bar, name, classes, classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } };
  };
  const items = [
    ...['home', 'runs', 'challenges', 'leaderboard', 'analytics'].map((n) => item('side', n)),
    ...['home', 'runs', 'challenges', 'analytics'].map((n) => item('bottom', n)),
  ];
  const noop = () => {};
  const sandbox = {
    document: {
      getElementById: () => null,
      querySelector: () => null,
      querySelectorAll: (selector) => {
        const name = (selector.match(/data-tab="(\w+)"/) || [])[1];
        const bottomOnly = selector.startsWith('.bottom-tab-nav');
        return items.filter((i) => (!name || i.name === name) && (!bottomOnly || i.bar === 'bottom'));
      },
    },
    window: { dispatchEvent: noop },
    Event: function () {},
    setTimeout: noop,
    tabCache: { analytics: true },
    loadWeeklyGoal: noop,
    loadAchievements: noop,
  };
  vm.createContext(sandbox);
  vm.runInContext(`${body}\nswitchTab(${JSON.stringify(tab)});`, sandbox);
  return items.filter((i) => i.classes.has('active')).map((i) => `${i.bar}:${i.name}`);
}

const tabs = ['home', 'runs', 'challenges', 'leaderboard', 'analytics', 'achievements'];
console.log(JSON.stringify(Object.fromEntries(tabs.map((t) => [t, highlightedAfter(t)]))));
