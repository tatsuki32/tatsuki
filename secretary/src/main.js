/* What Cloudflare runs: the Worker (worker.js), and the door for the booking page. `Booking` answers only to the tany.im Worker's
   service binding: it has no address on the web. Kept apart so the tests can load worker.js without Cloudflare's own modules. */
import { WorkerEntrypoint } from "cloudflare:workers";
import { bookingCall } from "./worker.js";
export { default, Clock, Room, Cal } from "./worker.js";
export class Booking extends WorkerEntrypoint {
  busy(from, to) { return bookingCall(this.env, "busy", { from, to }); }
  book(b) { return bookingCall(this.env, "book", b); }
  unbook(b) { return bookingCall(this.env, "unbook", b); }
  refresh() { return bookingCall(this.env, "refresh", {}); }
}
