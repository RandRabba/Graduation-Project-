// Navigation after an action (like the PHP redirect after a POST): the page is drawn again from the updated data, also
// when only the #hash differs. Inside the dashboard this happens in place (ui/layout.js navigate: the change already
// made the data in memory out of date, so it is read again); otherwise a normal page load.
import { navigateTo } from './scope.js';
export function go(target) {
  const u = new URL(target, location.href);
  const same = u.pathname === location.pathname && u.search === location.search;
  navigateTo(u.href, { replace: same });
}
