package forge.screens.match.views;

import java.util.HashMap;
import java.util.Map;

import com.badlogic.gdx.graphics.Color;
import com.badlogic.gdx.utils.Align;

import forge.Forge;
import forge.Graphics;
import forge.assets.FSkinFont;
import forge.game.GameView;
import forge.game.phase.PhaseType;
import forge.game.player.PlayerView;
import forge.localinstance.properties.ForgePreferences.FPref;
import forge.model.FModel;
import forge.screens.match.MatchController;
import forge.screens.match.MatchScreen;
import forge.toolbox.FDisplayObject;
import forge.util.Utils;

/**
 * Landscape mode, "Always Show Phases" setting: a translucent column on the right of the field that stays up for the
 * whole match. It says whose turn it is, and lists every phase with the current one lit. The field makes room for it,
 * so it never covers a card. A dot marks the phases the game stops at during that player's turn.
 */
public class VPhaseTracker extends FDisplayObject {
    private static final FSkinFont TURN_FONT = FSkinFont.get(13);
    private static final FSkinFont PHASE_FONT = FSkinFont.get(12);
    private static final float MAX_WIDTH_RATIO = 0.12f; //of the screen
    private static final float PAD = Utils.scale(4);
    private static final float DOT = Utils.scale(4);

    private static final Color GLASS = new Color(30 / 255f, 35 / 255f, 40 / 255f, 0.62f); //same glass as the player panels
    private static final Color EDGE = new Color(1f, 1f, 1f, 0.12f);
    private static final Color MY_TURN = new Color(0.20f, 0.62f, 0.32f, 0.92f);
    private static final Color OTHER_TURN = new Color(0.72f, 0.24f, 0.20f, 0.92f);
    private static final Color IDLE_TEXT = new Color(1f, 1f, 1f, 0.55f);
    private static final Color STOP_DOT = new Color(1f, 1f, 1f, 0.75f);

    private static final Map<String, String> TEXTS = new HashMap<>();

    private static int enabledCache = -1;

    /** @return true if the setting is on and the screen is wide enough to use it */
    public static boolean isTurnedOn() {
        if (!Forge.isLandscapeMode()) { return false; }
        if (enabledCache < 0) { reload(); }
        return enabledCache > 0;
    }

    /** Call when the setting changes. */
    public static void reload() {
        enabledCache = FModel.getPreferences().getPrefBoolean(FPref.UI_PHASE_TRACKER) ? 1 : 0;
    }

    private final Runnable onTap;

    /** @param onTap0 opens the list where the phase stops can be changed */
    public VPhaseTracker(Runnable onTap0) {
        onTap = onTap0;
    }

    /** @return the width that fits the longest phase name, within reason */
    public float getPreferredWidth(float screenWidth) {
        float max = 0;
        for (PhaseType phase : VUnifiedPhase.ORDER) {
            max = Math.max(max, PHASE_FONT.getBounds(getCaption(phase)).width);
        }
        return Math.round(Math.min(max + 3 * PAD + DOT + Utils.scale(4), screenWidth * MAX_WIDTH_RATIO));
    }

    //shorter than the unified label's names, to keep the column narrow
    private static String getCaption(PhaseType phase) {
        return switch (phase) {
            case COMBAT_BEGIN -> getText("lblPhaseShortBeginCombat", "Combat");
            case COMBAT_DECLARE_ATTACKERS -> getText("lblPhaseShortAttackers", "Attackers");
            case COMBAT_DECLARE_BLOCKERS -> getText("lblPhaseShortBlockers", "Blockers");
            case COMBAT_DAMAGE -> getText("lblPhaseShortDamage", "Damage");
            default -> VUnifiedPhase.getPhaseName(phase);
        };
    }

    //kept, because looking up a text the language doesn't have is too slow to do for every frame
    private static String getText(String key, String english) {
        return TEXTS.computeIfAbsent(key, k -> Forge.getLocalizer().getMessageorUseDefault(k, english));
    }

    @Override
    public boolean tap(float x, float y, int count) {
        onTap.run();
        return true;
    }

    @Override
    public void draw(Graphics g) {
        final float w = getWidth(), h = getHeight();
        g.fillRect(GLASS, 0, 0, w, h);
        g.drawLine(1, EDGE, 0, 0, 0, h);

        final MatchController controller = MatchController.instance;
        final GameView game = controller == null ? null : controller.getGameView();
        final PlayerView turn = game == null ? null : game.getPlayerTurn();
        if (turn == null) { return; } //the game hasn't started

        final boolean mine = controller.isLocalPlayer(turn);
        final Color accent = mine ? MY_TURN : OTHER_TURN;
        final float headerHeight = Math.min(Utils.scale(40), h / 6);
        g.fillRect(accent, 0, 0, w, headerHeight);
        if (mine && controller.getLocalPlayerCount() == 1) {
            g.drawText(getText("lblPhaseTrackerYourTurn", "YOUR TURN"),
                    TURN_FONT, Color.WHITE, PAD, 0, w - 2 * PAD, headerHeight, false, Align.center, true);
        } else { //the name says more than "opponent" with several of them, or when players share the screen
            g.drawText(turn.getName(), TURN_FONT, Color.WHITE, PAD, 0, w - 2 * PAD, headerHeight * 0.55f, false, Align.center, true);
            g.drawText(mine ? getText("lblTurn", "Turn") : getText("lblPhaseTrackerTheirTurn", "THEIR TURN"), PHASE_FONT, Color.WHITE, PAD, headerHeight * 0.5f, w - 2 * PAD, headerHeight * 0.45f, false, Align.center, true);
        }

        final PhaseType current = game.getPhase();
        final VPlayerPanel panel = MatchScreen.getPlayerPanels().get(turn);
        final float gap = Math.max(1f, Utils.scale(1));
        final float rowHeight = (h - headerHeight - gap) / VUnifiedPhase.ORDER.length;
        final float textLeft = 2 * PAD + DOT;
        float y = headerHeight + gap;
        for (PhaseType phase : VUnifiedPhase.ORDER) {
            final boolean active = phase == current;
            if (active) {
                g.fillRoundRect(accent, gap, y + gap, w - 2 * gap, rowHeight - 2 * gap, Utils.scale(3));
            }
            final VPhaseIndicator.PhaseLabel label = panel == null ? null : panel.getPhaseIndicator().getLabel(phase);
            if (label != null && label.getStopAtPhase()) {
                g.fillRoundRect(STOP_DOT, PAD, y + (rowHeight - DOT) / 2, DOT, DOT, DOT / 2);
            }
            g.drawText(getCaption(phase), PHASE_FONT, active ? Color.WHITE : IDLE_TEXT, textLeft, y, w - textLeft - PAD, rowHeight, false, Align.left, true);
            y += rowHeight;
        }
    }
}
