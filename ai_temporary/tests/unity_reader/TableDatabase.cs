using System ;
using System.Buffers.Binary ;
using System.Collections.Generic ;
using System.IO ;
using System.IO.Compression ;
using System.Text ;

namespace TableMasterUnity
{
	/// <summary>
	/// エクスポートした .tmb の、Unity 用の読み込み。Format.md を基に作り、Unity で使える C# 9 と .NET Standard 2.1 の範囲で書く。
	/// </summary>
	public sealed class TableDatabase
	{
		private const uint Nothing = 0xFFFFFFFF ;

		public sealed class Column
		{
			public string Name ;
			public int Type ;
			public int Form ;
			public bool Nullable ;
			public int Length ;
			public int Values ;
			public uint Nulls ;
		}

		public sealed class Key
		{
			public string Name ;
			public bool Primary ;
			public bool Unique ;
			public int Form ;
			public int[] Columns ;
			public uint Search ;
		}

		public sealed class Table
		{
			public string Name ;
			public int Count ;
			public Column[] Columns ;
			public Key[] Keys ;
		}

		private readonly byte[] m_body ;
		private readonly int m_textCount ;
		private readonly int m_textOffsets ;
		private readonly int m_textBytes ;

		public string Hash { get ; }
		public Table[] Tables { get ; }

		public TableDatabase( byte[] file )
		{
			if( file.Length < 64 || Encoding.ASCII.GetString( file, 0, 4 ) != "TMTB" || BinaryPrimitives.ReadUInt16LittleEndian( file.AsSpan( 4 ) ) != 1 || file[ 7 ] != 0 )
			{
				throw new InvalidDataException( "対応していない形式です。" ) ;
			}
			int header = Position( file, 8 ), stored = Position( file, 12 ), size = Position( file, 16 ) ;
			var hash = new StringBuilder() ;
			for( int i = 0 ; i < 32 ; i ++ )
			{
				hash.Append( file[ 24 + i ].ToString( "x2" ) ) ;
			}
			Hash = hash.ToString() ;
			m_body = Unpack( file, header, stored, size ) ;
			if( Crc32( m_body ) != BinaryPrimitives.ReadUInt32LittleEndian( file.AsSpan( 20 ) ) )
			{
				throw new InvalidDataException( "データが壊れています。" ) ;
			}
			m_textCount = At( 0 ) ;
			m_textOffsets = At( 4 ) ;
			m_textBytes = At( 8 ) ;
			Tables = new Table[ Position( file, 56 ) ] ;
			for( int i = 0 ; i < Tables.Length ; i ++ )
			{
				Tables[ i ] = ReadTable( At( 12 ) + i * 32 ) ;
			}
		}

		private static int Position( byte[] data, int place ) => checked( ( int )BinaryPrimitives.ReadUInt32LittleEndian( data.AsSpan( place ) ) ) ;

		private int At( int place ) => Position( m_body, place ) ;

		private uint Raw( int place ) => BinaryPrimitives.ReadUInt32LittleEndian( m_body.AsSpan( place ) ) ;

		private static byte[] Unpack( byte[] file, int start, int stored, int size )
		{
			var body = new byte[ size ] ;
			if( file[ 6 ] == 0 )
			{
				Buffer.BlockCopy( file, start, body, 0, size ) ;
				return body ;
			}
			if( file[ 6 ] != 1 )
			{
				throw new InvalidDataException( "対応していない圧縮方式です。" ) ;
			}
			// .NET Standard 2.1 に zlib の読み込みはないため、先頭の 2 バイトを飛ばして Deflate として読む
			using var source = new DeflateStream( new MemoryStream( file, start + 2, stored - 2 ), CompressionMode.Decompress ) ;
			int done = 0 ;
			while( done < size )
			{
				int count = source.Read( body, done, size - done ) ;
				if( count == 0 )
				{
					throw new InvalidDataException( "データが途中で終わっています。" ) ;
				}
				done += count ;
			}
			return body ;
		}

		private static uint Crc32( byte[] data )
		{
			var table = new uint[ 256 ] ;
			for( uint i = 0 ; i < 256 ; i ++ )
			{
				uint value = i ;
				for( int bit = 0 ; bit < 8 ; bit ++ )
				{
					value = ( value & 1 ) != 0 ? ( value >> 1 ) ^ 0xEDB88320 : value >> 1 ;
				}
				table[ i ] = value ;
			}
			uint crc = 0xFFFFFFFF ;
			foreach( byte value in data )
			{
				crc = ( crc >> 8 ) ^ table[ ( crc ^ value ) & 0xFF ] ;
			}
			return ~crc ;
		}

		private Table ReadTable( int place )
		{
			var table = new Table { Name = Text( At( place ) ), Count = At( place + 4 ), Columns = new Column[ At( place + 8 ) ], Keys = new Key[ At( place + 16 ) ] } ;
			for( int i = 0 ; i < table.Columns.Length ; i ++ )
			{
				int at = At( place + 12 ) + i * 24 ;
				table.Columns[ i ] = new Column
				{
					Name = Text( At( at ) ), Type = m_body[ at + 4 ], Form = m_body[ at + 5 ], Nullable = ( m_body[ at + 6 ] & 1 ) != 0,
					Length = At( at + 8 ), Values = At( at + 12 ), Nulls = Raw( at + 16 )
				} ;
			}
			for( int i = 0 ; i < table.Keys.Length ; i ++ )
			{
				int at = At( place + 20 ) + i * 24 ;
				bool primary = ( m_body[ at + 4 ] & 1 ) != 0 ;
				var columns = new int[ At( at + 8 ) ] ;
				for( int j = 0 ; j < columns.Length ; j ++ )
				{
					columns[ j ] = At( At( at + 12 ) + j * 4 ) ;
				}
				table.Keys[ i ] = new Key
				{
					Name = primary ? "" : Text( At( at ) ), Primary = primary, Unique = ( m_body[ at + 4 ] & 2 ) != 0,
					Form = m_body[ at + 5 ], Columns = columns, Search = Raw( at + 16 )
				} ;
			}
			return table ;
		}

		private ReadOnlySpan<byte> TextBytes( int index )
		{
			int start = At( m_textOffsets + index * 4 ), end = At( m_textOffsets + index * 4 + 4 ) ;
			return m_body.AsSpan( m_textBytes + start, end - start ) ;
		}

		private string Text( int index ) => Encoding.UTF8.GetString( TextBytes( index ) ) ;

		/// <summary>格納の形で整数を読む。符号なし 64 ビットは、同じビット列の long で返す。</summary>
		private long Integer( int form, int start, int index )
		{
			var data = m_body.AsSpan( start ) ;
			switch( form )
			{
				case 1: return data[ index ] ;
				case 2: return ( sbyte )data[ index ] ;
				case 3: return BinaryPrimitives.ReadUInt16LittleEndian( data.Slice( index * 2 ) ) ;
				case 4: return BinaryPrimitives.ReadInt16LittleEndian( data.Slice( index * 2 ) ) ;
				case 5: return BinaryPrimitives.ReadUInt32LittleEndian( data.Slice( index * 4 ) ) ;
				case 6: return BinaryPrimitives.ReadInt32LittleEndian( data.Slice( index * 4 ) ) ;
				case 7: return unchecked( ( long )BinaryPrimitives.ReadUInt64LittleEndian( data.Slice( index * 8 ) ) ) ;
				case 8: return BinaryPrimitives.ReadInt64LittleEndian( data.Slice( index * 8 ) ) ;
				default: throw new InvalidDataException( "整数ではない形です。" ) ;
			}
		}

		/// <summary>値を、カラムの型で返す。配列のカラムでは、番号を「レコード × 長さ + 要素」とする。</summary>
		public object Value( Column column, int index )
		{
			if( column.Nulls != Nothing && ( m_body[ checked( ( int )column.Nulls ) + index / 8 ] >> ( index % 8 ) & 1 ) != 0 )
			{
				return null ;
			}
			switch( column.Type )
			{
				case 11: return BitConverter.Int32BitsToSingle( BinaryPrimitives.ReadInt32LittleEndian( m_body.AsSpan( column.Values + index * 4 ) ) ) ;
				case 12: return BitConverter.Int64BitsToDouble( BinaryPrimitives.ReadInt64LittleEndian( m_body.AsSpan( column.Values + index * 8 ) ) ) ;
			}
			long value = Integer( column.Form, column.Values, index ) ;
			switch( column.Type )
			{
				case 1: return value != 0 ;
				case 2: return ( byte )value ;
				case 3: return ( sbyte )value ;
				case 4: return ( short )value ;
				case 5: return ( ushort )value ;
				case 6: return ( int )value ;
				case 7: return ( uint )value ;
				case 8: return value ;
				case 9: return unchecked( ( ulong )value ) ;
				case 10: return ( char )value ;
				case 13: return Text( ( int )value ) ;
				default: throw new InvalidDataException( "対応していない型です。" ) ;
			}
		}

		/// <summary>キーの値で検索し、レコードの番号を返す。値は、カラムの型で渡す。</summary>
		public List<int> Find( Table table, Key key, object[] values )
		{
			var result = new List<int>() ;
			var wanted = new long[ values.Length ] ;
			for( int i = 0 ; i < values.Length ; i ++ )
			{
				switch( values[ i ] )
				{
					case string text: wanted[ i ] = FindText( Encoding.UTF8.GetBytes( text ) ) ; break ;
					case char letter: wanted[ i ] = letter ; break ;
					case bool flag: wanted[ i ] = flag ? 1 : 0 ; break ;
					case ulong large: wanted[ i ] = unchecked( ( long )large ) ; break ;
					default: wanted[ i ] = Convert.ToInt64( values[ i ] ) ; break ;
				}
				if( values[ i ] is string && wanted[ i ] < 0 )
				{
					return result ;
				}
			}
			int low = 0, high = table.Count ;
			while( low < high )
			{
				int middle = low + ( high - low ) / 2 ;
				if( Compare( table, key, Record( key, middle ), wanted ) < 0 )
				{
					low = middle + 1 ;
				}
				else
				{
					high = middle ;
				}
			}
			for( ; low < table.Count && Compare( table, key, Record( key, low ), wanted ) == 0 ; low ++ )
			{
				result.Add( Record( key, low ) ) ;
			}
			return result ;
		}

		private int Record( Key key, int index ) => key.Search == Nothing ? index : ( int )Integer( key.Form, checked( ( int )key.Search ), index ) ;

		private int Compare( Table table, Key key, int record, long[] wanted )
		{
			for( int i = 0 ; i < wanted.Length ; i ++ )
			{
				var column = table.Columns[ key.Columns[ i ] ] ;
				long value = Integer( column.Form, column.Values, record ) ;
				int result = column.Type == 9 ? unchecked( ( ulong )value ).CompareTo( unchecked( ( ulong )wanted[ i ] ) ) : value.CompareTo( wanted[ i ] ) ;
				if( result != 0 )
				{
					return result ;
				}
			}
			return 0 ;
		}

		private int FindText( byte[] text )
		{
			int low = 0, high = m_textCount ;
			while( low < high )
			{
				int middle = low + ( high - low ) / 2 ;
				if( TextBytes( middle ).SequenceCompareTo( text ) < 0 )
				{
					low = middle + 1 ;
				}
				else
				{
					high = middle ;
				}
			}
			return low < m_textCount && TextBytes( low ).SequenceEqual( text ) ? low : -1 ;
		}
	}
}
