using System.Buffers.Binary;
using System.Globalization;
using System.Text;

namespace LinkLab.Core;

public enum ChecksumKind { None, Crc16Modbus, Sum8, Xor8, Lrc, Crc32 }
public enum WordOrder { ABCD, BADC, CDAB, DCBA }

public static class ByteTools
{
    public static byte[] ParseHex(string text)
    {
        var clean = new StringBuilder();
        for (int i = 0; i < text.Length; i++)
        {
            char c = text[i];
            if (char.IsWhiteSpace(c) || c is ',' or '-' or ':' or '_' or ';') continue;
            if (c == '0' && i + 1 < text.Length && text[i + 1] is 'x' or 'X') { i++; continue; }
            if (!Uri.IsHexDigit(c)) throw new FormatException($"HEX 中包含无效字符：{c}");
            clean.Append(c);
        }
        if (clean.Length % 2 != 0) throw new FormatException("HEX 必须由完整字节组成，例如 01 03 00 00。");
        return Convert.FromHexString(clean.ToString());
    }

    public static string Hex(ReadOnlySpan<byte> bytes) => bytes.IsEmpty ? "" : string.Create(checked(bytes.Length * 3 - 1), bytes, static (target, source) =>
    {
        const string digits = "0123456789ABCDEF";
        int index = 0;
        foreach (byte value in source)
        {
            if (index != 0) target[index++] = ' ';
            target[index++] = digits[value >> 4];
            target[index++] = digits[value & 15];
        }
    });

    public static string Printable(ReadOnlySpan<byte> bytes) => string.Create(Encoding.UTF8.GetCharCount(bytes), bytes, static (target, source) =>
    {
        Encoding.UTF8.GetChars(source, target);
        foreach (ref char character in target)
            if (char.IsControl(character) && character is not '\r' and not '\n' and not '\t') character = '·';
    });

    private static readonly ushort[] Crc16Table = BuildCrc16Table();
    private static ushort[] BuildCrc16Table()
    {
        var table = new ushort[256];
        for (int value = 0; value < table.Length; value++)
        {
            int remainder = value;
            for (int bit = 0; bit < 8; bit++) remainder = (remainder >> 1) ^ ((remainder & 1) != 0 ? 0xA001 : 0);
            table[value] = (ushort)remainder;
        }
        return table;
    }

    public static ushort Crc16(ReadOnlySpan<byte> bytes)
    {
        ushort crc = 0xFFFF;
        foreach (byte value in bytes) crc = (ushort)((crc >> 8) ^ Crc16Table[(crc ^ value) & 255]);
        return crc;
    }
    public static uint Crc32(ReadOnlySpan<byte> bytes)
    {
        uint crc = 0xFFFFFFFF;
        foreach (var b in bytes)
        {
            crc ^= b;
            for (int n = 0; n < 8; n++) crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
        }
        return ~crc;
    }
    public static byte[] AppendChecksum(byte[] data, ChecksumKind kind)
    {
        int length = kind switch
        {
            ChecksumKind.None => 0,
            ChecksumKind.Crc16Modbus => 2,
            ChecksumKind.Sum8 or ChecksumKind.Xor8 or ChecksumKind.Lrc => 1,
            ChecksumKind.Crc32 => 4,
            _ => throw new ArgumentOutOfRangeException(nameof(kind))
        };
        var result = new byte[data.Length + length];
        data.CopyTo(result, 0);
        var check = result.AsSpan(data.Length);
        if (kind == ChecksumKind.Crc16Modbus) BinaryPrimitives.WriteUInt16LittleEndian(check, Crc16(data));
        else if (kind == ChecksumKind.Crc32) BinaryPrimitives.WriteUInt32LittleEndian(check, Crc32(data));
        else if (kind == ChecksumKind.Xor8) { foreach (byte value in data) check[0] ^= value; }
        else if (length == 1)
        {
            int sum = 0;
            foreach (byte value in data) sum += value;
            check[0] = unchecked((byte)(kind == ChecksumKind.Lrc ? -sum : sum));
        }
        return result;
    }
    public static bool ValidRtu(ReadOnlySpan<byte> data) => data.Length >= 4 && Crc16(data[..^2]) == BinaryPrimitives.ReadUInt16LittleEndian(data[^2..]);

    public static int Number(string value)
    {
        value = value.Trim();
        return value.StartsWith("0x", StringComparison.OrdinalIgnoreCase)
            ? int.Parse(value[2..], NumberStyles.HexNumber, CultureInfo.InvariantCulture)
            : int.Parse(value, CultureInfo.InvariantCulture);
    }

    public static string Decode(ushort[] registers, int offset, string type, WordOrder order)
    {
        if (offset >= registers.Length) return "—";
        ushort val = registers[offset];
        if (type == "UInt16") return val.ToString(CultureInfo.InvariantCulture);
        if (type == "Int16") return unchecked((short)val).ToString(CultureInfo.InvariantCulture);
        if (type == "HEX") return $"0x{val:X4}";
        if (offset + 1 >= registers.Length) return "需 2 个寄存器";
        byte[] bytes = [(byte)(val >> 8), (byte)val, (byte)(registers[offset + 1] >> 8), (byte)registers[offset + 1]];
        bytes = order switch { WordOrder.BADC => [bytes[1], bytes[0], bytes[3], bytes[2]], WordOrder.CDAB => [bytes[2], bytes[3], bytes[0], bytes[1]], WordOrder.DCBA => [bytes[3], bytes[2], bytes[1], bytes[0]], _ => bytes };
        uint bits = BinaryPrimitives.ReadUInt32BigEndian(bytes);
        return type switch { "UInt32" => bits.ToString(CultureInfo.InvariantCulture), "Int32" => unchecked((int)bits).ToString(CultureInfo.InvariantCulture), "Float32" => BitConverter.UInt32BitsToSingle(bits).ToString("G9", CultureInfo.InvariantCulture), _ => throw new ArgumentException("未知数值类型") };
    }
}
