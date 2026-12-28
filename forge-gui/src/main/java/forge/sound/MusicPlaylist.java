package forge.sound;

import forge.util.MyRandom;

import java.io.File;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.Collections;
import java.util.Deque;
import java.util.List;

public enum MusicPlaylist {
    BLACK       ("black/"),
    BLUE        ("blue/"),
    RED         ("red/"),
    GREEN       ("green/"),
    WHITE       ("white/"),
    COLORLESS   ("colorless/"),
    CASTLE      ("castle/"),
    CAVE        ("cave/"),
    TOWN        ("town/"),
    BOSS        ("boss/"),
    MENUS       ("menus/"),
    MATCH       ("match/");

    private final String subDir;
    private final Deque<File> upcoming = new ArrayDeque<>(); //shuffled, so every track plays once before any repeats
    private File mostRecentTrack;
    private File[] filenames;

    MusicPlaylist(String subDir0) {
        subDir = subDir0;
    }

    public static void invalidateMusicPlaylist() {
        for (MusicPlaylist playlist : values()) {
            playlist.filenames = null;
        }
    }

    public String getSubDir() {
        return this.subDir;
    }

    public synchronized String getRandomFilename() {
        if (filenames == null) {
            upcoming.clear();
            try {
                File musicDir = SoundSystem.findMusicDirectory(this);
                if(musicDir != null)
                    filenames = musicDir.listFiles(SoundSystem.PLAYABLE_AUDIO);
                else
                    filenames = new File[0];

                if (filenames == null)
                    filenames = new File[0];
            }
            catch (Exception e) {
                e.printStackTrace();
                filenames = new File[0];
            }
        }

        if (filenames.length == 0) { return null; }

        if (upcoming.isEmpty()) {
            List<File> shuffled = Arrays.asList(filenames.clone());
            Collections.shuffle(shuffled, MyRandom.getRandom());
            upcoming.addAll(shuffled);
            if (upcoming.size() > 1 && upcoming.peek().equals(mostRecentTrack)) {
                upcoming.add(upcoming.poll()); //don't play the same track twice in a row
            }
        }
        mostRecentTrack = upcoming.poll();
        return mostRecentTrack.getPath();
    }
}
