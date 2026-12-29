using System ;
using System.Buffers.Binary ;
using System.Collections.Generic ;
using System.IO ;
using System.IO.Compression ;
using System.Text ;

namespace TableMasterCheck
{
	/// <summary>
	/// エクスポートした .tmb の読み込み。共通コードの Format.md だけを基に作ったもの。
	/// </summary>
	public sealed class TableDatabase
	{
		private const uint Nothing = 0xFFFFFFFF ;

		private readonly byte[] m_body ;
		private readonly int m_textCount ;
		private readonly int m_textOffsets ;
		private readonly int m_textBytes ;

		public string Hash { get ; }
		public IReadOnlyList<Table> Tables { get ; }

		public sealed record Column( string Name, int Type, int Form, bool Nullable, int Length, int Values, uint Nulls ) ;
		public sealed record Key( string Name, bool Primary, bool Unique, int Form, int[] Columns, uint Search ) ;
		public sealed record Table( string Name, int Count, Column[] Columns, Key[] Keys ) ;

		public TableDatabase( byte[] file )
		{
			if( file.Length < 64 || Encoding.ASCII.GetString( file, 0, 4 ) != "TMTB" || BinaryPrimitives.ReadUInt16LittleEndian( file.AsSpan( 4 ) ) != 1 || file[ 7 ] != 0 )
			{
				throw new InvalidDataException( "対応していない形式です。" ) ;
			}
			int header = Position( file, 8 ), stored = Position( file, 12 ), size = Position( file, 16 ) ;
			Hash = Convert.ToHexString( file, 24, 32 ).ToLowerInvariant() ;
			m_body = file[ 6 ] switch
			{
				0 => file.AsSpan( header, stored ).ToArray(),
				1 => Decompress( file, header, stored, size ),
				_ => throw new InvalidDataException( "対応していない圧縮方式です。" )
			} ;
			if( m_body.Length != size || Crc32( m_body ) != BinaryPrimitives.ReadUInt32LittleEndian( file.AsSpan( 20 ) ) )
			{
				throw new InvalidDataException( "データが壊れています。" ) ;
			}
			m_textCount = At( 0 ) ;
			m_textOffsets = At( 4 ) ;
			m_textBytes = At( 8 ) ;
			var tables = new Table[ Position( file, 56 ) ] ;
			for( int i = 0 ; i < tables.Length ; i ++ )
			{
				tables[ i ] = ReadTable( At( 12 ) + i * 32 ) ;
			}
			Tables = tables ;
		}

		private static int Position( byte[] data, int place ) => checked( ( int )BinaryPrimitives.ReadUInt32LittleEndian( data.AsSpan( place ) ) ) ;

		private int At( int place ) => Position( m_body, place ) ;

		private uint Raw( int place ) => BinaryPrimitives.ReadUInt32LittleEndian( m_body.AsSpan( place ) ) ;

		private static byte[] Decompress( byte[] file, int start, int stored, int size )
		{
			using var source = new ZLibStream( new MemoryStream( file, start, stored ), CompressionMode.Decompress ) ;
			using var result = new MemoryStream( size ) ;
			source.CopyTo( result ) ;
			return result.ToArray() ;
		}

		private static uint Crc32( byte[] data )
		{
			uint crc = 0xFFFFFFFF ;
			foreach( byte value in data )
			{
				crc ^= value ;
				for( int bit = 0 ; bit < 8 ; bit ++ )
				{
					crc = ( crc & 1 ) != 0 ? ( crc >> 1 ) ^ 0xEDB88320 : crc >> 1 ;
				}
			}
			return ~crc ;
		}

		private Table ReadTable( int place )
		{
			var columns = new Column[ At( place + 8 ) ] ;
			for( int i = 0 ; i < columns.Length ; i ++ )
			{
				int at = At( place + 12 ) + i * 24 ;
				columns[ i ] = new Column( Text( At( at ) ), m_body[ at + 4 ], m_body[ at + 5 ], ( m_body[ at + 6 ] & 1 ) != 0, At( at + 8 ), At( at + 12 ), Raw( at + 16 ) ) ;
			}
			var keys = new Key[ At( place + 16 ) ] ;
			for( int i = 0 ; i < keys.Length ; i ++ )
			{
				int at = At( place + 20 ) + i * 24 ;
				var parts = new int[ At( at + 8 ) ] ;
				for( int j = 0 ; j < parts.Length ; j ++ )
				{
					parts[ j ] = At( At( at + 12 ) + j * 4 ) ;
				}
				bool primary = ( m_body[ at + 4 ] & 1 ) != 0 ;
				keys[ i ] = new Key( primary ? "" : Text( At( at ) ), primary, ( m_body[ at + 4 ] & 2 ) != 0, m_body[ at + 5 ], parts, Raw( at + 16 ) ) ;
			}
			return new Table( Text( At( place ) ), At( place + 4 ), columns, keys ) ;
		}

		private ReadOnlySpan<byte> TextBytes( int index )
		{
			int start = At( m_textOffsets + index * 4 ), end = At( m_textOffsets + index * 4 + 4 ) ;
			return m_body.AsSpan( m_textBytes + start, end - start ) ;
		}

		private string Text( int index ) => Encoding.UTF8.GetString( TextBytes( index ) ) ;

		/// <summary>格納の形で値を読む。整数は、符号付きと符号なしの 64 ビットの両方が収まる型で返す。</summary>
		private Int128 Integer( int form, int start, int index )
		{
			var data = m_body.AsSpan( start ) ;
			return form switch
			{
				1 => data[ index ],
				2 => ( sbyte )data[ index ],
				3 => BinaryPrimitives.ReadUInt16LittleEndian( data[ ( index * 2 ).. ] ),
				4 => BinaryPrimitives.ReadInt16LittleEndian( data[ ( index * 2 ).. ] ),
				5 => BinaryPrimitives.ReadUInt32LittleEndian( data[ ( index * 4 ).. ] ),
				6 => BinaryPrimitives.ReadInt32LittleEndian( data[ ( index * 4 ).. ] ),
				7 => BinaryPrimitives.ReadUInt64LittleEndian( data[ ( index * 8 ).. ] ),
				8 => BinaryPrimitives.ReadInt64LittleEndian( data[ ( index * 8 ).. ] ),
				_ => throw new InvalidDataException( "整数ではない形です。" )
			} ;
		}

		/// <summary>値を読む。配列のカラムでは、番号を「レコード × 長さ + 要素」とする。</summary>
		public object? Value( Column column, int index )
		{
			if( column.Nulls != Nothing && ( m_body[ checked( ( int )column.Nulls ) + index / 8 ] >> ( index % 8 ) & 1 ) != 0 )
			{
				return null ;
			}
			return column.Type switch
			{
				1 => Integer( column.Form, column.Values, index ) != 0,
				10 => ( char )Integer( column.Form, column.Values, index ),
				11 => BinaryPrimitives.ReadSingleLittleEndian( m_body.AsSpan( column.Values + index * 4 ) ),
				12 => BinaryPrimitives.ReadDoubleLittleEndian( m_body.AsSpan( column.Values + index * 8 ) ),
				13 => Text( ( int )Integer( column.Form, column.Values, index ) ),
				_ => Integer( column.Form, column.Values, index )
			} ;
		}

		/// <summary>キーの値で検索し、レコードの番号を返す。</summary>
		public List<int> Find( Table table, Key key, object[] values )
		{
			var wanted = new Int128[ values.Length ] ;
			for( int i = 0 ; i < values.Length ; i ++ )
			{
				wanted[ i ] = values[ i ] switch
				{
					string text => FindText( Encoding.UTF8.GetBytes( text ) ),
					char letter => letter,
					bool flag => flag ? 1 : 0,
					Int128 number => number,
					_ => throw new ArgumentException( "キーに使えない型です。" )
				} ;
				if( values[ i ] is string && wanted[ i ] < 0 )
				{
					return [] ;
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
			var result = new List<int>() ;
			for( ; low < table.Count && Compare( table, key, Record( key, low ), wanted ) == 0 ; low ++ )
			{
				result.Add( Record( key, low ) ) ;
			}
			return result ;
		}

		private int Record( Key key, int index ) => key.Search == Nothing ? index : ( int )Integer( key.Form, checked( ( int )key.Search ), index ) ;

		private int Compare( Table table, Key key, int record, Int128[] wanted )
		{
			for( int i = 0 ; i < wanted.Length ; i ++ )
			{
				var column = table.Columns[ key.Columns[ i ] ] ;
				int result = Integer( column.Form, column.Values, record ).CompareTo( wanted[ i ] ) ;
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
