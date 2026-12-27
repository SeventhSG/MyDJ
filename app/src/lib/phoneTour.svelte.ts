// The get started cards show once, and again from Settings.
const KEY = "mydj.phone.tour";
class PhoneTour {
  open = $state(typeof localStorage !== "undefined" && !localStorage.getItem(KEY));
  close() { this.open = false; localStorage.setItem(KEY, "1"); }
}
export const tour = new PhoneTour();
