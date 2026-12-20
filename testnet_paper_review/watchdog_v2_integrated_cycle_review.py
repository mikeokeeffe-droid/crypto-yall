"""Offline-only composition of authenticated context, private relay and delivery.

The callbacks are private process/credential fixture seams, not deployment
authority. No caller-supplied receipt or endpoint is accepted by a CLI. The
root checkpoint lock remains held throughout the read and heartbeat attempt.
"""
from testnet_paper_review import watchdog_v2_authenticated_delivery_review as delivery
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary

REVIEW_HOLD = True


def _review_cycle(store, *, binding_id, directory, owner, context,
                  spawn_pair, read_credential, spawn_delivery,
                  verify_pair_stopped=lambda: None, verify_delivery_stopped=lambda: None,
                  allow_active=False):
    context.verify()
    initial = store.load()
    def send_child(state, url, legacy):
        delivery._deliver_child(spawn_delivery(), state, url, legacy)
        verify_delivery_stopped()

    if initial.phase=="WATCHING" and allow_active is True:
        # Continuing an open position must not even construct a flat delivery
        # capability, read the heartbeat credential, or spawn a delivery child.
        def send():
            raise delivery.DeliveryHold("HOLD: active monitoring cannot deliver flat heartbeat")
    else:
        send = delivery._Delivery(store, initial, context=context,
                                  read_credential=read_credential, deliver=send_child)

    def launch(request):
        observer, broker = spawn_pair()
        receipt = relay._relay(request, observer, broker)
        verify_pair_stopped()
        return receipt

    return boundary._review_cycle(store, binding_id=binding_id, directory=directory,
        owner=owner, verify_context=context.verify, deliver_once=send,allow_active=allow_active,
        observe_once=lambda: ipc._invoke_bound(store, binding_id=binding_id,
            verify_context=context.verify, launch_once=launch,allow_active=allow_active))


def main():
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
