// The small window of Cocbot.exe: what is being loaded, or why the bot does not start.
// It is there only while there is something to say. The public methods are called from the
// thread that does the work.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Threading;
using System.Windows.Forms;

sealed class LoadWindow : Form
{
    static readonly Color Back = Color.FromArgb(27, 20, 14);
    static readonly Color Bright = Color.FromArgb(246, 236, 220);
    static readonly Color Soft = Color.FromArgb(176, 158, 134);
    const int Wide = 480;
    const int High = 208;

    // The user closed the window while something was loaded.
    public volatile bool Quit;
    readonly Label title = new Label();
    readonly Label text = new Label();
    readonly Label detail = new Label();
    readonly PictureBox picture = new PictureBox();
    readonly Bar bar = new Bar();
    readonly Button again = new Button();
    readonly Button close = new Button();
    readonly Button show = new Button();
    // A short start needs no window: it appears only when something takes a moment.
    readonly System.Windows.Forms.Timer late = new System.Windows.Forms.Timer();
    readonly ManualResetEvent answered = new ManualResetEvent(false);
    float scale = 1f;
    bool asking;
    bool retry;
    bool calm;
    string file; // what the user may send to us

    public LoadWindow(string exe)
    {
        using (Graphics screen = Graphics.FromHwnd(IntPtr.Zero)) scale = screen.DpiX / 96f;
        Text = "Cocbot";
        BackColor = Back;
        ForeColor = Bright;
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        DoubleBuffered = true;
        ClientSize = new Size(Px(Wide), Px(High));
        try
        {
            Icon = Icon.ExtractAssociatedIcon(exe);
            picture.Image = Native.Picture(exe, Px(48));
        }
        catch (Exception) { } // only a picture
        picture.SizeMode = PictureBoxSizeMode.Zoom;
        Put(picture, 28, 24, 48, 48);
        Write(title, "Segoe UI Semibold", 26, Bright);
        Put(title, 86, 24, Wide - 114, 46);
        Write(text, "Segoe UI", 15, Bright);
        Put(text, 28, 92, Wide - 56, 46);
        Put(bar, 28, 146, Wide - 56, 10);
        Write(detail, "Segoe UI", 12, Soft);
        Put(detail, 28, 166, Wide - 56, 22);
        Shape(close, "Close", false);
        Shape(again, "Try again", true);
        Shape(show, "Show file", false);
        show.Click += delegate { ShowFile(); };
        close.Click += delegate { Answer(false); };
        again.Click += delegate { Answer(true); };
        late.Interval = 1000;
        late.Tick += delegate { Appear(); };
        CreateHandle(); // messages of the other thread need it before the window is shown
    }

    protected override bool ShowWithoutActivation { get { return calm; } }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        Native.DarkFrame(Handle);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        using (SolidBrush gold = new SolidBrush(Bar.Gold))
            e.Graphics.FillRectangle(gold, 0, 0, ClientSize.Width, Px(3));
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        // Windows shuts down: nothing holds it up.
        if (e.CloseReason == CloseReason.WindowsShutDown)
        {
            Answer(false);
            base.OnFormClosing(e);
            return;
        }
        e.Cancel = true; // hidden at once, the work ends at the next safe point
        Quit = true;
        Vanish();
        Answer(false);
    }

    // -- for the working thread --------------------------------------------------------------

    // `now`: something is loaded, so show it at once.
    public void Status(string sentence, bool now)
    {
        Do(delegate
        {
            Arrange(sentence, false);
            detail.Text = "";
            bar.Value = -1;
            if (Quit || Visible) return;
            if (now) Appear();
            else late.Start();
        });
    }

    public void Progress(long done, long total)
    {
        Do(delegate
        {
            if (total <= 0) { bar.Value = -1; return; }
            bar.Value = Math.Min(1.0, (double)done / total);
            detail.Text = string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0:0.0} of {1:0.0} MB", done / 1048576.0, total / 1048576.0);
        });
    }

    // The window of the bot is there. The next time comes by itself, in the middle of
    // something else the user does: then this window does not take the keyboard.
    public void Away() { Do(delegate { Vanish(); calm = true; }); }

    // Shows why it does not go on; true: once more. `about` (may be null) says more.
    public bool Ask(string reason, string about)
    {
        answered.Reset();
        Do(delegate
        {
            asking = true;
            Quit = false;
            file = about;
            Arrange(reason, true);
            Appear();
            if (!calm) Activate();
            again.Focus();
            calm = false;
        });
        answered.WaitOne();
        return retry;
    }

    public void Finish()
    {
        try { BeginInvoke(new MethodInvoker(Application.ExitThread)); }
        catch (InvalidOperationException) { Application.Exit(); } // closed by Windows
    }

    // -- inside ------------------------------------------------------------------------------

    void Do(MethodInvoker work)
    {
        try { BeginInvoke(work); }
        catch (InvalidOperationException) { retry = false; answered.Set(); } // closed by Windows
    }

    void Answer(bool more)
    {
        if (!asking) return;
        asking = false;
        retry = more;
        if (!more) Vanish();
        answered.Set();
    }

    void ShowFile()
    {
        try { Process.Start("explorer.exe", "/select,\"" + file + "\""); }
        catch (Exception) { } // no Explorer: nothing else could show it
    }

    void Appear()
    {
        late.Stop();
        if (Visible) return;
        CenterToScreen();
        Show();
    }

    void Vanish()
    {
        late.Stop();
        Hide();
    }

    void Arrange(string sentence, bool failed)
    {
        title.Text = failed ? "That did not work" : "Cocbot";
        text.Text = sentence;
        bar.Visible = detail.Visible = !failed;
        again.Visible = close.Visible = failed;
        show.Visible = failed && file != null;
        Size room = new Size(Px(Wide - 64), int.MaxValue);
        int needed = TextRenderer.MeasureText(sentence, text.Font, room,
            TextFormatFlags.WordBreak | TextFormatFlags.TextBoxControl).Height;
        text.Height = Math.Max(Px(46), needed + Px(4));
        int more = text.Height - Px(46);
        ClientSize = new Size(Px(Wide), Px(High) + more);
        bar.Top = Px(146) + more;
        detail.Top = Px(166) + more;
        int row = Px(152) + more;
        close.SetBounds(ClientSize.Width - Px(28 + 110), row, Px(110), Px(34));
        again.SetBounds(close.Left - Px(10 + 190), row, Px(190), Px(34));
        show.SetBounds(Px(28), row, Px(104), Px(34));
    }

    int Px(int value) { return (int)Math.Round(value * scale); }

    void Put(Control control, int x, int y, int width, int height)
    {
        control.SetBounds(Px(x), Px(y), Px(width), Px(height));
        control.BackColor = Back;
        Controls.Add(control);
    }

    void Write(Label label, string font, int size, Color color)
    {
        label.Font = new Font(font, size * scale, GraphicsUnit.Pixel);
        label.ForeColor = color;
        label.TextAlign = label == title ? ContentAlignment.MiddleLeft : ContentAlignment.TopLeft;
        label.UseMnemonic = false;
    }

    void Shape(Button button, string caption, bool main)
    {
        button.Text = caption;
        button.Font = new Font(main ? "Segoe UI Semibold" : "Segoe UI", 13 * scale, GraphicsUnit.Pixel);
        button.FlatStyle = FlatStyle.Flat;
        button.UseVisualStyleBackColor = false;
        button.BackColor = main ? Bar.Gold : Color.FromArgb(58, 45, 32);
        button.ForeColor = main ? Back : Bright;
        button.FlatAppearance.BorderSize = 0;
        button.FlatAppearance.MouseOverBackColor = main ? Bar.Light : Color.FromArgb(76, 59, 43);
        button.FlatAppearance.MouseDownBackColor = main ? Bar.Gold : Color.FromArgb(44, 34, 24);
        button.Cursor = Cursors.Hand;
        button.Visible = false;
        Controls.Add(button);
    }
}

// A gold bar; without a known end (Value below 0) a piece of it wanders.
sealed class Bar : Control
{
    public static readonly Color Gold = Color.FromArgb(232, 176, 50);
    public static readonly Color Light = Color.FromArgb(250, 208, 106);
    static readonly Color Track = Color.FromArgb(56, 43, 31);
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    double value = -1;
    double step;

    public Bar()
    {
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint, true);
        timer.Interval = 30;
        timer.Tick += delegate { step = (step + 0.016) % 1.0; Invalidate(); };
    }

    public double Value
    {
        set { this.value = value; Wander(); Invalidate(); }
    }

    protected override void OnVisibleChanged(EventArgs e)
    {
        base.OnVisibleChanged(e);
        Wander();
    }

    void Wander() { timer.Enabled = Visible && value < 0; }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        RectangleF all = new RectangleF(0, 0, Width - 1, Height - 1);
        using (GraphicsPath path = Rounded(all))
        using (SolidBrush brush = new SolidBrush(Track))
        {
            g.FillPath(brush, path);
            float from = 0, width = (float)(all.Width * value);
            if (value < 0)
            {
                width = all.Width * 0.3f;
                from = (float)(step * (all.Width + width)) - width;
                g.SetClip(path);
            }
            else if (width <= 0) return;
            RectangleF part = new RectangleF(from, 0, Math.Max(width, all.Height), all.Height);
            using (GraphicsPath inner = Rounded(part))
            using (LinearGradientBrush gold = new LinearGradientBrush(new RectangleF(0, -1, 1, Height + 2), Light, Gold, 90f))
                g.FillPath(gold, inner);
        }
    }

    static GraphicsPath Rounded(RectangleF r)
    {
        GraphicsPath path = new GraphicsPath();
        path.AddArc(r.X, r.Y, r.Height, r.Height, 90, 180);
        path.AddArc(r.Right - r.Height, r.Y, r.Height, r.Height, 270, 180);
        path.CloseFigure();
        return path;
    }
}
