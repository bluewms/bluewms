import { expect, test } from '@odoo/hoot';
import { PdaCapture } from '@blue_barcode_base/scanning/pda_capture';

function setup(input = null) {
    const emitted = [];
    let scheduled;
    let active = true;
    const capture = new PdaCapture({
        emit: (barcode) => emitted.push(barcode),
        isActive: () => active,
        input,
        timers: {
            setTimeout(callback) { scheduled = callback; },
            clearTimeout() { scheduled = undefined; },
        },
    });
    const target = input || {};
    return {
        capture, emitted, target,
        deactivate() { active = false; },
        expire() { scheduled?.(); },
        keydown(key, modifiers = {}) {
            capture.keydown({
                key, target, preventDefault() {}, stopPropagation() {}, ...modifiers,
            });
        },
    };
}

test('scanner terminators without a barcode do not emit an empty scan', () => {
    const input = {value: '\r\n\t'};
    const {capture, emitted} = setup(input);
    capture.inputEvent({target: input, stopPropagation() {}});
    expect(emitted).toEqual([]);
    expect(input.value).toBe('');
});

test('keyboard scan preserves the GS1 separator and Enter emits only once', () => {
    const {emitted, expire, keydown} = setup();
    for (const key of 'AB') {
        keydown(key);
    }
    keydown(']', {ctrlKey: true});
    keydown('C');
    keydown('Enter');
    expire();
    expect(emitted).toEqual(['AB\x1dC']);
});

test('input suffix is removed without trimming barcode contents', () => {
    const input = {value: '  QR\x1dDATA \r\n'};
    const {capture, emitted, expire} = setup(input);
    capture.inputEvent({target: input, stopPropagation() {}});
    expire();
    expect(emitted).toEqual(['  QR\x1dDATA ']);
});

test('a pending scan does not fire after scanning is deactivated or destroyed', () => {
    const active = setup();
    active.keydown('X');
    active.capture.destroy();
    active.expire();
    expect(active.emitted).toEqual([]);

    const inactive = setup();
    inactive.keydown('Y');
    inactive.deactivate();
    inactive.expire();
    expect(inactive.emitted).toEqual([]);
});
