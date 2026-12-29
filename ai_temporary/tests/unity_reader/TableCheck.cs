using System ;
using System.Collections.Generic ;
using System.Globalization ;
using System.IO ;
using System.Text ;

namespace TableMasterUnity
{
	/// <summary>
	/// 出力したフォルダの Expected.json の全項目が、バイナリの内容に一致するかを確かめる。
	/// </summary>
	public static class TableCheck
	{
		/// <summary>確かめた項目の数を返す。食い違いがあれば例外を出す。</summary>
		public static int Run( string folder )
		{
			var schema = ( Dictionary<string, object> )Json.Parse( File.ReadAllText( Path.Combine( folder, "Schema.json" ) ) ) ;
			var expected = ( Dictionary<string, object> )Json.Parse( File.ReadAllText( Path.Combine( folder, "Expected.json" ) ) ) ;
			var data = new TableDatabase( File.ReadAllBytes( Path.Combine( folder, ( string )schema[ "binary" ] ) ) ) ;
			int count = 0 ;
			void Same( object want, object got, string place )
			{
				count ++ ;
				if( !Equals( want, got ) )
				{
					throw new InvalidDataException( $"{place}: {want ?? "null"} のはずが {got ?? "null"} でした。" ) ;
				}
			}
			Same( schema[ "schemaHash" ], data.Hash, "定義のハッシュ" ) ;
			Same( expected[ "schemaHash" ], data.Hash, "Expected.json のハッシュ" ) ;
			var tables = ( List<object> )expected[ "tables" ] ;
			Same( tables.Count, data.Tables.Length, "テーブルの数" ) ;
			for( int t = 0 ; t < tables.Count ; t ++ )
			{
				var item = ( Dictionary<string, object> )tables[ t ] ;
				var table = data.Tables[ t ] ;
				Same( item[ "name" ], table.Name, "テーブルの名前" ) ;
				Same( Int( item[ "rowCount" ] ), table.Count, table.Name ) ;
				foreach( Dictionary<string, object> row in ( List<object> )item[ "rows" ] )
				{
					int index = Int( row[ "index" ] ) ;
					var values = ( Dictionary<string, object> )row[ "values" ] ;
					Same( values.Count, table.Columns.Length, table.Name ) ;
					foreach( var column in table.Columns )
					{
						string place = $"{table.Name}[ {index} ].{column.Name}" ;
						if( column.Length == 0 )
						{
							Same( Convert( column.Type, values[ column.Name ] ), data.Value( column, index ), place ) ;
							continue ;
						}
						var elements = ( List<object> )values[ column.Name ] ;
						Same( elements.Count, column.Length, place ) ;
						for( int i = 0 ; i < column.Length ; i ++ )
						{
							Same( Convert( column.Type, elements[ i ] ), data.Value( column, index * column.Length + i ), place ) ;
						}
					}
				}
				foreach( Dictionary<string, object> lookup in ( List<object> )item[ "lookups" ] )
				{
					var key = Array.Find( table.Keys, k => k.Name == ( string )lookup[ "key" ] ) ;
					var given = ( List<object> )lookup[ "values" ] ;
					var values = new object[ given.Count ] ;
					for( int i = 0 ; i < values.Length ; i ++ )
					{
						values[ i ] = Convert( table.Columns[ key.Columns[ i ] ].Type, given[ i ] ) ;
					}
					var found = data.Find( table, key, values ) ;
					var indexes = ( List<object> )lookup[ "indexes" ] ;
					Same( indexes.Count, Math.Min( found.Count, 100 ), $"{table.Name} の検索" ) ;
					for( int i = 0 ; i < indexes.Count ; i ++ )
					{
						Same( Int( indexes[ i ] ), found[ i ], $"{table.Name} の検索" ) ;
					}
				}
			}
			return count ;
		}

		private static int Int( object value ) => int.Parse( ( ( Json.Number )value ).Text, CultureInfo.InvariantCulture ) ;

		private static object Convert( int type, object value )
		{
			var culture = CultureInfo.InvariantCulture ;
			if( value == null || value is bool )
			{
				return value ;
			}
			if( value is string word )
			{
				return type == 10 ? ( object )word[ 0 ] : word ;
			}
			string text = ( ( Json.Number )value ).Text ;
			switch( type )
			{
				case 2: return byte.Parse( text, culture ) ;
				case 3: return sbyte.Parse( text, culture ) ;
				case 4: return short.Parse( text, culture ) ;
				case 5: return ushort.Parse( text, culture ) ;
				case 6: return int.Parse( text, culture ) ;
				case 7: return uint.Parse( text, culture ) ;
				case 8: return long.Parse( text, culture ) ;
				case 9: return ulong.Parse( text, culture ) ;
				case 11: return float.Parse( text, NumberStyles.Float, culture ) ;
				case 12: return double.Parse( text, NumberStyles.Float, culture ) ;
				default: throw new InvalidDataException( "対応していない型です。" ) ;
			}
		}

		/// <summary>64 ビットの整数を失わない、最小の JSON の読み込み。Unity の JsonUtility は、任意の項目名を読めない。</summary>
		private sealed class Json
		{
			public sealed class Number
			{
				public string Text ;
			}

			private readonly string m_text ;
			private int m_place ;

			private Json( string text ) => m_text = text ;

			public static object Parse( string text ) => new Json( text ).Read() ;

			private char Next()
			{
				while( char.IsWhiteSpace( m_text[ m_place ] ) )
				{
					m_place ++ ;
				}
				return m_text[ m_place ] ;
			}

			private object Read()
			{
				switch( Next() )
				{
					case '{':
						var items = new Dictionary<string, object>() ;
						Each( '}', () =>
						{
							Next() ;
							string name = Word() ;
							Next() ;
							m_place ++ ;
							items[ name ] = Read() ;
						} ) ;
						return items ;
					case '[':
						var list = new List<object>() ;
						Each( ']', () => list.Add( Read() ) ) ;
						return list ;
					case '"':
						return Word() ;
				}
				int start = m_place ;
				while( m_place < m_text.Length && ",]} \t\r\n".IndexOf( m_text[ m_place ] ) < 0 )
				{
					m_place ++ ;
				}
				string text = m_text.Substring( start, m_place - start ) ;
				switch( text )
				{
					case "null": return null ;
					case "true": return true ;
					case "false": return false ;
					default: return new Number { Text = text } ;
				}
			}

			private void Each( char end, Action read )
			{
				m_place ++ ;
				while( Next() != end )
				{
					if( m_text[ m_place ] == ',' )
					{
						m_place ++ ;
						continue ;
					}
					read() ;
				}
				m_place ++ ;
			}

			private string Word()
			{
				var result = new StringBuilder() ;
				for( m_place ++ ; m_text[ m_place ] != '"' ; m_place ++ )
				{
					char letter = m_text[ m_place ] ;
					if( letter == '\\' )
					{
						letter = m_text[ ++ m_place ] ;
						int index = "bfnrt".IndexOf( letter ) ;
						if( index >= 0 )
						{
							letter = "\b\f\n\r\t"[ index ] ;
						}
						else if( letter == 'u' )
						{
							letter = ( char )int.Parse( m_text.Substring( m_place + 1, 4 ), NumberStyles.HexNumber, CultureInfo.InvariantCulture ) ;
							m_place += 4 ;
						}
					}
					result.Append( letter ) ;
				}
				m_place ++ ;
				return result.ToString() ;
			}
		}
	}
}
