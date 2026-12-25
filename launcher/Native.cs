// What the .NET Framework has no call for: a sharp window, and the console of the caller.
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;

static class Native
{
    static readonly int[] Streams = { -10, -11, -12 }; // input, output, errors

    // Cocbot.exe has no console of its own. For "Cocbot.exe screen" it uses the one it was
    // started from, so that the Python it starts writes there too; an output that the caller
    // sent elsewhere stays. False: there is none.
    public static bool JoinConsole()
    {
        IntPtr[] given = new IntPtr[3];
        bool[] sent = new bool[3];
        for (int i = 0; i < 3; i++)
        {
            given[i] = GetStdHandle(Streams[i]);
            sent[i] = given[i] != IntPtr.Zero && given[i] != new IntPtr(-1) && GetFileType(given[i]) != 0;
        }
        bool joined = AttachConsole(-1);
        for (int i = 0; i < 3; i++)
        {
            if (sent[i]) SetStdHandle(Streams[i], given[i]);
            else if (joined) SetStdHandle(Streams[i], OpenConsole(i == 0 ? "CONIN$" : "CONOUT$"));
            else SetStdHandle(Streams[i], IntPtr.Zero);
        }
        return joined;
    }

    static IntPtr OpenConsole(string name)
    {
        Security inherit = new Security();
        inherit.Length = Marshal.SizeOf(typeof(Security));
        inherit.Inherit = true;
        return CreateFile(name, 0xC0000000, 3, ref inherit, 3, 0, IntPtr.Zero);
    }

    // Whether the window of the bot is there: an app window or a tab of a browser.
    public static bool PanelOpen()
    {
        bool found = false;
        EnumWindows(delegate(IntPtr window, IntPtr unused)
        {
            if (!IsWindowVisible(window)) return true;
            StringBuilder name = new StringBuilder(256);
            GetClassName(window, name, name.Capacity);
            string kind = name.ToString();
            if (kind != "Chrome_WidgetWin_1" && kind != "MozillaWindowClass") return true;
            name.Length = 0;
            GetWindowText(window, name, name.Capacity);
            found = name.ToString().StartsWith("Cocbot", StringComparison.OrdinalIgnoreCase);
            return !found;
        }, IntPtr.Zero);
        return found;
    }

    // The user has just clicked on Cocbot.exe: the window of the bot may come to the front.
    public static void LetOthersInFront() { AllowSetForegroundWindow(-1); }

    public static void DarkFrame(IntPtr window)
    {
        int yes = 1;
        try { DwmSetWindowAttribute(window, 20, ref yes, 4); }
        catch (Exception) { } // an older Windows: a light frame
    }

    // The icon of a program in the wanted size; null when it has none.
    public static Image Picture(string file, int size)
    {
        IntPtr[] icons = new IntPtr[1];
        int[] ids = new int[1];
        if (PrivateExtractIcons(file, 0, size, size, icons, ids, 1, 0) != 1 || icons[0] == IntPtr.Zero) return null;
        try { using (Icon icon = Icon.FromHandle(icons[0])) return icon.ToBitmap(); }
        finally { DestroyIcon(icons[0]); }
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Security
    {
        public int Length;
        public IntPtr Descriptor;
        [MarshalAs(UnmanagedType.Bool)] public bool Inherit;
    }

    delegate bool WindowSeen(IntPtr window, IntPtr unused);

    [DllImport("kernel32.dll")] static extern bool AttachConsole(int process);
    [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int stream);
    [DllImport("kernel32.dll")] static extern bool SetStdHandle(int stream, IntPtr handle);
    [DllImport("kernel32.dll")] static extern int GetFileType(IntPtr handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr CreateFile(string name, uint access, int share, ref Security security, int how, int flags, IntPtr like);
    [DllImport("user32.dll")] static extern bool EnumWindows(WindowSeen seen, IntPtr unused);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetClassName(IntPtr window, StringBuilder name, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetWindowText(IntPtr window, StringBuilder text, int size);
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int process);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool DestroyIcon(IntPtr icon);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int PrivateExtractIcons(string file, int index, int width, int height, IntPtr[] icons, int[] ids, int count, int flags);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window, int what, ref int value, int size);
}
