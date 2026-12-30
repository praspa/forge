package forge.toolbox;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.Input;
import com.badlogic.gdx.Input.Keys;
import com.badlogic.gdx.InputProcessor;
import com.badlogic.gdx.graphics.Color;
import com.badlogic.gdx.graphics.GL20;
import com.badlogic.gdx.graphics.glutils.ShapeRenderer;
import com.badlogic.gdx.math.MathUtils;
import com.badlogic.gdx.math.Rectangle;

import forge.Forge;
import forge.card.CardZoom;
import forge.deck.FDeckEditor;
import forge.menu.FDropDown;
import forge.screens.FScreen;
import forge.screens.TabPageScreen;
import forge.screens.match.MatchScreen;

/**
 * A pointer driven by a gamepad, so every screen that works by touch also works with a controller.
 * <p>
 * Screens with their own button mapping (matches, the deck editor, Adventure) keep it, and only use the pointer after
 * the stick moves it. Everywhere else the D-pad jumps between the things that can be tapped.
 */
public final class GamepadCursor {
    private static final float DEADZONE = 0.2f;
    private static final float SCREENS_PER_SECOND = 1.1f;
    private static final float SCROLLS_PER_SECOND = 14f;
    private static final float REPEAT_DELAY = 0.4f;
    private static final float REPEAT_INTERVAL = 0.09f;
    private static final float IDLE_SECONDS = 4f;

    private static final Map<Class<?>, Boolean> tapHandlers = new HashMap<>();

    private static float x = -1, y = -1;
    private static float moveX, moveY, scrollX, scrollY;
    private static float idleTime, repeatTime;
    private static int repeatKey;
    private static boolean visible, pressed, injecting, focusPending, skipDraw;
    private static int mouseX, mouseY;
    private static FContainer lastRoot;
    private static Target focus;
    private static ShapeRenderer shapes;

    private GamepadCursor() {
    }

    /** Something the D-pad can jump to: a widget, or one row of a list, which draws its rows itself. */
    private record Target(FDisplayObject widget, int row, FScrollPane pane, Rectangle bounds) {
        Rectangle currentBounds() {
            if (row >= 0) {
                final FList<?> list = (FList<?>) widget;
                return rowBounds(list, row, list.screenPos.x, list.screenPos.y);
            }
            return widget.screenPos;
        }

        void scrollIntoView() {
            if (row >= 0) {
                ((FList<?>) widget).scrollIntoView(row);
            } else if (pane != null) {
                pane.scrollIntoView(widget);
            }
        }

        boolean isInView() {
            final Rectangle view = pane == null ? null : pane.screenPos;
            final float cx = bounds.x + bounds.width / 2, cy = bounds.y + bounds.height / 2;
            return cx >= 0 && cy >= 0 && cx < Forge.getScreenWidth() && cy < Forge.getScreenHeight()
                    && (view == null || view.contains(cx, cy));
        }
    }

    /** True while a gamepad button holds the pointer down. */
    public static boolean isPressed() {
        return pressed;
    }

    /** True while an event from the gamepad is delivered, which has no event time of its own. */
    public static boolean isInjecting() {
        return injecting;
    }

    /** The row of this list the D-pad has jumped to, or -1. */
    public static int getFocusedRow(FList<?> list) {
        return visible && focus != null && focus.widget == list && focus.row < list.getCount() ? focus.row : -1;
    }

    /** Leave the pointer out of this frame, for a list that marks the focused row itself, below something it shows on top. */
    public static void skipDraw() {
        skipDraw = true;
    }

    //--- input from the controller listener

    /** Set a stick axis, using the left stick for the pointer except in Adventure, where it moves the player. */
    public static void setStick(boolean left, boolean horizontal, float value) {
        value = Math.abs(value) < DEADZONE ? 0 : Math.signum(value) * (Math.abs(value) - DEADZONE) / (1 - DEADZONE);
        if (left != Forge.isMobileAdventureMode) {
            if (horizontal) { moveX = value; } else { moveY = value; }
        } else if (!Forge.isMobileAdventureMode) {
            if (horizontal) { scrollX = value; } else { scrollY = value; }
        }
    }

    public static void releaseAll() {
        moveX = moveY = scrollX = scrollY = 0;
        repeatKey = 0;
        if (pressed) {
            release();
        }
    }

    /** @return true if the pointer used the button, false to leave it to the current screen */
    public static boolean buttonDown(int key) {
        if (Forge.getTransitionScreen() != null) {
            return !Forge.isMobileAdventureMode;
        }
        if (hasOwnMapping()) {
            if (isDpad(key)) {
                hide();
                return false;
            }
            if (!visible) {
                return false;
            }
            switch (key) {
                case Keys.BUTTON_A:
                    press();
                    return true;
                case Keys.BUTTON_Y:
                    longPress();
                    return true;
                default:
                    return false;
            }
        }

        switch (key) {
            case Keys.DPAD_UP:
            case Keys.DPAD_DOWN:
            case Keys.DPAD_LEFT:
            case Keys.DPAD_RIGHT:
                Forge.endKeyInput();
                moveFocus(key);
                startRepeat(key);
                break;
            case Keys.BUTTON_A:
                if (Forge.endKeyInput()) { break; } //done typing
                if (visible) {
                    press();
                } else {
                    show();
                }
                break;
            case Keys.BUTTON_B:
                goBack();
                break;
            case Keys.BUTTON_Y:
                if (visible) {
                    longPress();
                }
                break;
            case Keys.BUTTON_L1:
                pageOrTab(-1);
                break;
            case Keys.BUTTON_R1:
                pageOrTab(1);
                break;
            case Keys.BUTTON_START:
                Forge.showMenu();
                break;
        }
        return true;
    }

    /** @return true if the pointer used the matching button down */
    public static boolean buttonUp(int key) {
        if (key == repeatKey) {
            repeatKey = 0;
        }
        if (key == Keys.BUTTON_A && pressed) {
            release();
            return true;
        }
        return !hasOwnMapping();
    }

    /** Repeat a held D-pad direction, for screens with their own mapping too. */
    public static void startRepeat(int key) {
        if (isDpad(key)) {
            repeatKey = key;
            repeatTime = REPEAT_DELAY;
        }
    }

    //--- once per frame

    public static void update(float delta) {
        if (Gdx.input.getX() != mouseX || Gdx.input.getY() != mouseY) { //a real mouse, trackpad or touch takes over
            mouseX = Gdx.input.getX();
            mouseY = Gdx.input.getY();
            if (!pressed) {
                hide();
            }
        }

        final FContainer root = getRoot();
        if (root != lastRoot) {
            lastRoot = root;
            focus = null;
            focusPending = root instanceof FDropDown || root instanceof FOverlay;
        } else if (focusPending && visible) { //its layout is only known after it was drawn
            focusPending = focus == null && !hasOwnMapping() && !focusFirst();
        }

        if (moveX != 0 || moveY != 0) {
            show();
            focus = null;
            focusPending = false;
            final float speed = SCREENS_PER_SECOND * Forge.getScreenHeight() * delta * (float) Math.hypot(moveX, moveY);
            moveTo(x + moveX * speed, y + moveY * speed);
        } else if (focus != null) {
            final Rectangle bounds = focus.currentBounds(); //follow it when the screen scrolls or is laid out again
            moveTo(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
        }

        if (scrollX != 0 || scrollY != 0) {
            show();
            focus = null;
            final InputProcessor input = Gdx.input.getInputProcessor();
            final float amount = SCROLLS_PER_SECOND * delta;
            if (input != null) {
                final boolean sideways = Math.abs(scrollX) > Math.abs(scrollY); //one way at a time, so it doesn't drift
                inject(() -> input.scrolled(sideways ? scrollX * amount : 0, sideways ? 0 : scrollY * amount));
            }
        }

        if (repeatKey != 0 && (repeatTime -= delta) <= 0) {
            repeatTime = REPEAT_INTERVAL;
            if (hasOwnMapping()) {
                Forge.sendGamepadKey(repeatKey);
            } else {
                moveFocus(repeatKey);
            }
        }

        idleTime += delta;
        if (visible && !pressed && idleTime > IDLE_SECONDS && hasOwnMapping()) {
            hide(); //hand the A button back to the screen
        }
    }

    public static void draw() {
        final boolean skip = skipDraw;
        skipDraw = false;
        if (!visible || skip) {
            return;
        }
        if (shapes == null) {
            shapes = new ShapeRenderer();
        }
        final float w = Gdx.graphics.getWidth(), h = Gdx.graphics.getHeight();
        final float size = h / 70f * (pressed ? 0.8f : 1f);
        Gdx.gl.glEnable(GL20.GL_BLEND);
        Gdx.gl.glBlendFunc(GL20.GL_SRC_ALPHA, GL20.GL_ONE_MINUS_SRC_ALPHA);
        shapes.getProjectionMatrix().setToOrtho(0, w, h, 0, 0, 1);
        shapes.updateMatrices();
        shapes.begin(ShapeRenderer.ShapeType.Filled);
        if (focus != null) {
            final Rectangle b = focus.currentBounds();
            final float t = Math.max(2f, h / 260f);
            shapes.setColor(Color.GOLD);
            shapes.rect(b.x, b.y, b.width, t);
            shapes.rect(b.x, b.y + b.height - t, b.width, t);
            shapes.rect(b.x, b.y, t, b.height);
            shapes.rect(b.x + b.width - t, b.y, t, b.height);
        }
        shapes.setColor(0, 0, 0, 0.75f);
        shapes.circle(x, y, size);
        shapes.setColor(Color.GOLD);
        shapes.circle(x, y, size * 0.8f);
        shapes.setColor(Color.WHITE);
        shapes.circle(x, y, size * 0.35f);
        shapes.end();
    }

    public static void dispose() {
        if (shapes != null) {
            shapes.dispose();
            shapes = null;
        }
    }

    //--- pointer events

    private static void inject(Runnable event) {
        injecting = true;
        try {
            event.run();
        } finally {
            injecting = false;
        }
    }

    private static void show() {
        idleTime = 0;
        if (visible) {
            return;
        }
        visible = true;
        if (x < 0) {
            x = Forge.getScreenWidth() / 2f;
            y = Forge.getScreenHeight() / 2f;
        }
        sendMove();
    }

    private static void hide() {
        visible = false;
        focus = null;
    }

    private static void moveTo(float x0, float y0) {
        x0 = MathUtils.clamp(x0, 0, Forge.getScreenWidth() - 1);
        y0 = MathUtils.clamp(y0, 0, Forge.getScreenHeight() - 1);
        if (x0 == x && y0 == y) {
            return;
        }
        x = x0;
        y = y0;
        sendMove();
    }

    private static void sendMove() {
        final InputProcessor input = Gdx.input.getInputProcessor();
        if (input == null) {
            return;
        }
        inject(() -> {
            if (pressed) {
                input.touchDragged((int) x, (int) y, 0);
            } else {
                input.mouseMoved((int) x, (int) y);
            }
        });
    }

    private static void press() {
        final InputProcessor input = Gdx.input.getInputProcessor();
        if (pressed || input == null) {
            return;
        }
        idleTime = 0;
        pressed = true;
        inject(() -> input.touchDown((int) x, (int) y, 0, Input.Buttons.LEFT));
    }

    private static void release() {
        idleTime = 0;
        pressed = false;
        focus = null; //what was there may be gone now
        final InputProcessor input = Gdx.input.getInputProcessor();
        if (input != null) {
            inject(() -> input.touchUp((int) x, (int) y, 0, Input.Buttons.LEFT));
        }
    }

    private static void longPress() {
        idleTime = 0;
        if (Gdx.input.getInputProcessor() == Forge.getInputProcessor()) {
            inject(() -> Forge.longPressAt(x, y));
        }
    }

    private static void sendKey(int key) {
        final InputProcessor input = Gdx.input.getInputProcessor();
        if (input != null) {
            inject(() -> {
                input.keyDown(key);
                input.keyUp(key);
            });
        }
    }

    private static void goBack() {
        if (getRoot() instanceof FDropDown menu) {
            menu.hide();
        } else {
            sendKey(Keys.ESCAPE);
        }
    }

    private static void pageOrTab(int direction) {
        if (FOverlay.getTopOverlay() == null && Forge.getCurrentScreen() instanceof TabPageScreen<?> tabs) {
            focus = null;
            tabs.cycleTabs(direction);
            return;
        }
        final InputProcessor input = Gdx.input.getInputProcessor();
        show();
        focus = null;
        if (input != null) {
            inject(() -> input.scrolled(0, direction * 5));
        }
    }

    //--- D-pad navigation

    private static boolean isDpad(int key) {
        return key == Keys.DPAD_UP || key == Keys.DPAD_DOWN || key == Keys.DPAD_LEFT || key == Keys.DPAD_RIGHT;
    }

    /** Whether the current screen or overlay handles gamepad buttons itself. */
    private static boolean hasOwnMapping() {
        if (Forge.isMobileAdventureMode) {
            return true;
        }
        final FOverlay overlay = FOverlay.getTopOverlay();
        if (overlay != null) {
            return overlay instanceof CardZoom;
        }
        final FScreen screen = Forge.getCurrentScreen();
        return screen instanceof MatchScreen || (screen instanceof FDeckEditor && findDropDown(screen) == null);
    }

    /** The front-most container that takes input. */
    private static FContainer getRoot() {
        if (Forge.isMobileAdventureMode) {
            return null;
        }
        FContainer root = FOverlay.getTopOverlay();
        if (root == null) {
            root = Forge.getCurrentScreen();
        }
        if (root == null) {
            return Forge.getSplashScreen();
        }
        final FDropDown menu = findDropDown(root);
        return menu == null ? root : menu;
    }

    private static FDropDown findDropDown(FContainer root) {
        for (int i = root.getChildCount() - 1; i >= 0; i--) { //the last one opened is in front
            if (root.getChildAt(i) instanceof FDropDown menu && menu.isPopup()) {
                return menu;
            }
        }
        return null;
    }

    private static List<Target> getTargets() {
        final List<Target> targets = new ArrayList<>();
        final FContainer root = getRoot();
        if (root == null) {
            return targets;
        }
        if (root instanceof FScreen screen && Forge.isLandscapeMode()) {
            final FScreen backdrop = screen.getLandscapeBackdropScreen();
            if (backdrop != null && backdrop != screen) {
                addTargets(backdrop, backdrop.screenPos.x, backdrop.screenPos.y, null, targets);
            }
        }
        addTargets(root, root.screenPos.x, root.screenPos.y, null, targets);
        return targets;
    }

    //screenPos is stale for widgets inside a scrolled out container, so positions are added up on the way down
    private static void addTargets(FContainer container, float left, float top, FScrollPane pane, List<Target> targets) {
        if (container instanceof FScrollPane scrollPane) {
            pane = scrollPane;
        }
        if (container instanceof FList<?> list) {
            for (int i = 0; i < list.getCount(); i++) {
                targets.add(new Target(list, i, list, rowBounds(list, i, left, top)));
            }
        }
        for (int i = 0; i < container.getChildCount(); i++) {
            final FDisplayObject child = container.getChildAt(i);
            if (!child.isVisible() || !child.isEnabled() || child.getWidth() <= 0 || child.getHeight() <= 0) {
                continue;
            }
            final float childLeft = left + child.getLeft(), childTop = top + child.getTop();
            final int count = targets.size();
            if (child instanceof FContainer inner) {
                addTargets(inner, childLeft, childTop, pane, targets);
                if (targets.size() > count || child instanceof FScrollPane) {
                    continue;
                }
            }
            if (isTappable(child)) {
                targets.add(new Target(child, -1, pane, new Rectangle(childLeft, childTop, child.getWidth(), child.getHeight())));
            }
        }
    }

    private static Rectangle rowBounds(FList<?> list, int row, float left, float top) {
        final float start = list.getItemStartPosition(row), size = list.getListItemRenderer().getItemHeight();
        return list.getListItemRenderer().layoutHorizontal()
                ? new Rectangle(left + start, top, size, list.getHeight())
                : new Rectangle(left, top + start, list.getWidth(), size);
    }

    private static boolean isTappable(FDisplayObject widget) {
        if (widget instanceof FLabel label && !label.isTappable()) {
            return false;
        }
        return tapHandlers.computeIfAbsent(widget.getClass(), type -> {
            try {
                return type.getMethod("tap", float.class, float.class, int.class).getDeclaringClass() != FDisplayObject.class;
            } catch (NoSuchMethodException e) {
                return false;
            }
        });
    }

    /** Focus the first menu item, or a dialog's first button. */
    private static boolean focusFirst() {
        Target first = null;
        for (Target target : getTargets()) {
            if (target.bounds.width > 0 && target.isInView()
                    && (first == null || (target.widget instanceof FButton && !(first.widget instanceof FButton)))) {
                first = target;
            }
        }
        setFocus(first);
        return first != null;
    }

    private static void setFocus(Target target) {
        if (target == null) {
            return;
        }
        show();
        focus = target;
        target.scrollIntoView();
    }

    private static void moveFocus(int key) {
        final List<Target> targets = getTargets();
        final boolean horizontal = key == Keys.DPAD_LEFT || key == Keys.DPAD_RIGHT;
        final int sign = key == Keys.DPAD_RIGHT || key == Keys.DPAD_DOWN ? 1 : -1;
        if (!visible) {
            show();
        }

        FScrollPane pane = focus == null ? null : focus.pane;
        if (focus == null) {
            for (Target target : targets) {
                if (target.pane != null && target.isInView() && target.bounds.contains(x, y)) {
                    pane = target.pane;
                }
            }
        }

        Target best = null;
        float bestScore = Float.MAX_VALUE;
        for (Target target : targets) {
            final boolean samePane = pane != null && target.pane == pane;
            if (!samePane && !target.isInView()) {
                continue; //only the list being browsed scrolls
            }
            final Rectangle b = target.bounds;
            final float along = sign * (horizontal ? b.x + b.width / 2 - x : b.y + b.height / 2 - y);
            if (along < 2f) {
                continue;
            }
            final float across = horizontal ? distance(y, b.y, b.height) : distance(x, b.x, b.width);
            if (across > 3 * along) {
                continue; //beside it, not in that direction
            }
            float score = along + 2 * across;
            if (across > 2 * along) {
                score += 2 * Forge.getScreenWidth(); //barely in that direction
            }
            if (!samePane && pane != null) {
                score += Forge.getScreenWidth(); //finish the list first
            }
            if (score < bestScore) {
                bestScore = score;
                best = target;
            }
        }
        setFocus(best);
    }

    private static float distance(float value, float start, float length) {
        return value < start ? start - value : Math.max(0, value - start - length);
    }
}
