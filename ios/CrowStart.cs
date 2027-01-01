// SPDX-License-Identifier: GPL-3.0-or-later
// Standalone .NET Framework launcher: no Python or Apple/device operations.
// Original launcher by 卟啉君; revision (iLoader 2.4.9 edition, UI/flow fixes) by 王八、寒枭.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("乌鸦服 iPhone 与 iPad 安装向导")]
[assembly: AssemblyVersion("0.4.3.0")]
[assembly: AssemblyFileVersion("0.4.3.0")]

class CrowStart
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr LoadLibraryEx(string file, IntPtr reserved, uint flags);
    [DllImport("kernel32.dll")]
    static extern bool FreeLibrary(IntPtr module);

    static string Sha(string path)
    {
        using (var hash = SHA256.Create())
        using (var stream = File.OpenRead(path))
            return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static string SafePath(string root, string relative)
    {
        if (Path.IsPathRooted(relative) || relative.IndexOf(':') >= 0)
            throw new InvalidDataException("Invalid embedded relative path");
        string full = Path.GetFullPath(Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar)));
        if (!full.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Embedded path escapes application folder");
        return full;
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool checkOnly = false;
        string reportFile = null;
        var json = new JavaScriptSerializer();
        json.MaxJsonLength = 4 * 1024 * 1024;
        var report = new Dictionary<string, object>();
        try
        {
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--check") checkOnly = true;
                else if (args[i] == "--report" && i + 1 < args.Length) reportFile = args[++i];
                else throw new ArgumentException("Unknown argument");
            }
            string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            report["launcher_version"] = "0.4.3";
            report["windows_version"] = Environment.OSVersion.Version.ToString();
            report["os_is_64_bit"] = Environment.Is64BitOperatingSystem;
            report["device_or_network_operations"] = 0;
            var missing = new List<string>();
            var damaged = new List<string>();
            Dictionary<string, string> expected;
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Crow.BaseFiles.json"))
            using (var reader = new StreamReader(stream, Encoding.UTF8))
                expected = json.Deserialize<Dictionary<string, string>>(reader.ReadToEnd());
            foreach (var row in expected)
            {
                string path = SafePath(root, row.Key);
                if (!File.Exists(path)) missing.Add(row.Key);
                else if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 || Sha(path) != row.Value)
                    damaged.Add(row.Key);
            }
            report["expected_files"] = expected.Count;
            report["edition"] = expected.ContainsKey("小更新使用说明.txt") ? "update" : "full";
            report["missing_files"] = missing;
            report["damaged_files"] = damaged;
            int code = 0;
            string message = "";
            if (missing.Count != 0 || damaged.Count != 0)
            {
                code = 2;
                message = "安装包不完整或文件已改变。\n缺少 " + missing.Count + " 项，摘要不符 " + damaged.Count + " 项。\n\n";
                if (missing.Contains("_internal/python312.dll"))
                    message += "缺少 _internal\\python312.dll。只有一个 EXE 无法运行本程序。\n\n";
                foreach (string file in missing.GetRange(0, Math.Min(5, missing.Count))) message += "缺少：" + file + "\n";
                foreach (string file in damaged.GetRange(0, Math.Min(5, damaged.Count))) message += "摘要不符：" + file + "\n";
                message += "\n请接收完整 ZIP，选择‘全部解压’，再运行‘启动安装向导.exe’。\n保留 _internal、tools 等配套文件夹；不要直接在压缩包预览中运行。";
                report["status"] = "PACKAGE_INCOMPLETE_OR_CHANGED";
            }
            else if (!Environment.Is64BitOperatingSystem || Environment.OSVersion.Version.Major < 10)
            {
                code = 3;
                message = "此分享包仅支持 Windows 10/11 64 位。无需另装 Python。";
                report["status"] = "UNSUPPORTED_WINDOWS";
            }
            else
            {
                string python = SafePath(root, "_internal/python312.dll");
                // Search only the verified DLL's own directory and Windows system DLLs.
                IntPtr handle = LoadLibraryEx(python, IntPtr.Zero, 0x00000100 | 0x00000800);
                if (handle == IntPtr.Zero)
                {
                    int error = Marshal.GetLastWin32Error();
                    code = 4;
                    report["status"] = "DEPENDENCY_LOAD_FAILED";
                    report["win32_error"] = error;
                    message = "配套文件完整，但 Windows 无法加载 Python DLL 或它的依赖。\n错误 " + error + "：" + new Win32Exception(error).Message +
                              "\n\n请打开完整版里的 platform-installers\\VC_redist.x64.exe，按提示安装或修复，再重新打开本向导。\n使用小更新时可到旧完整版里找。不要自行下载散装 DLL，也不要关闭安全软件。\n如果仍失败，把此提示反馈给制作者。";
                }
                else
                {
                    FreeLibrary(handle);
                    report["status"] = "READY";
                    report["python_dll_load"] = "passed";
                }
            }
            if (reportFile != null)
            {
                using (var output = new FileStream(reportFile, FileMode.CreateNew, FileAccess.Write))
                using (var writer = new StreamWriter(output, new UTF8Encoding(false)))
                    writer.Write(json.Serialize(report));
            }
            if (code != 0)
            {
                if (!checkOnly) MessageBox.Show(message, "Crow 安装向导 · 启动检查", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return code;
            }
            if (!checkOnly)
            {
                var start = new ProcessStartInfo(SafePath(root, "Crow-iOS-Installer.exe"));
                start.WorkingDirectory = root;
                start.UseShellExecute = false;
                Process.Start(start);
            }
            return 0;
        }
        catch (Exception exc)
        {
            // Do not expose file content, account data or credentials in diagnostics.
            if (!checkOnly) MessageBox.Show("启动检查未完成：" + exc.GetType().Name + "\n" + exc.Message,
                                          "Crow 安装向导 · 启动检查", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 5;
        }
    }
}
