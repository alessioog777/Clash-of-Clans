// Folders of an installation: removed and moved although something may hold them.
using System;
using System.IO;
using System.Threading;

static class Folder
{
    public static void Clear(string folder)
    {
        for (int tries = 0; Directory.Exists(folder); tries++)
        {
            try
            {
                // Directory.Delete stops at anything marked as read-only.
                DirectoryInfo all = new DirectoryInfo(folder);
                all.Attributes = FileAttributes.Directory;
                foreach (FileSystemInfo item in all.GetFileSystemInfos("*", SearchOption.AllDirectories))
                    if ((item.Attributes & FileAttributes.ReadOnly) != 0) item.Attributes &= ~FileAttributes.ReadOnly;
                Directory.Delete(folder, true);
            }
            catch (Exception) { if (tries >= 10) throw; }
            Thread.Sleep(tries == 0 ? 20 : 300);
        }
    }

    // A virus scanner may hold a new file for a moment.
    public static void Move(string from, string to)
    {
        for (int tries = 0; ; tries++)
        {
            try { Directory.Move(from, to); return; }
            catch (Exception) { if (tries >= 10) throw; }
            Thread.Sleep(300);
        }
    }
}
